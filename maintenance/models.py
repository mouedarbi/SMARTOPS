"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Gestion des interventions techniques, des techniciens et 
              synchronisation avec django-scheduler.
"""

import time

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.conf import settings
from schedule.models import Event, Calendar, EventRelation
from django.db.models.signals import post_save, post_delete, pre_delete, pre_save
from django.dispatch import receiver
from inventory.models import Building, Equipment
from datetime import timedelta
from django.utils import timezone

from django.core.exceptions import ValidationError
from django.utils.translation import get_language, gettext_lazy as _

from .calendars import (
    ASSIGNMENT, OWNER, TICKET, assignment_events, get_global_calendar, get_technician_calendar, member_event_bounds,
    ticket_event_bounds,
)


# Profils qui reçoivent des interventions : profil actif d'un intervenant terrain en service (compte actif, non
# supprimé). Sert à toutes les listes d'assignation (formulaire, équipe, API).
ASSIGNABLE_TECHNICIANS = Q(is_active=True, user__is_field_worker=True, user__is_active=True, user__is_deleted=False)


class Technician(models.Model):
    """
    Profil étendu pour les techniciens, lié au CustomUser. Actif seulement pour un intervenant terrain en service.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='technician_profile',
        limit_choices_to={'is_field_worker': True},
        verbose_name=_("Utilisateur")
    )
    specialties = models.JSONField(default=list, blank=True, help_text=_("Liste des compétences (ex: Electrique, Hydraulique)"), verbose_name=_("Spécialités"))
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username}"

    def clean(self):
        """Un profil n'est actif que pour un intervenant terrain en service (statut porté par le compte)."""
        super().clean()
        if self.is_active and self.user_id and not self.user.is_working_technician:
            raise ValidationError({'is_active': _(
                "Ce compte n'est pas un intervenant terrain en service : cochez « Intervenant terrain » dans sa "
                "fiche utilisateur (compte actif) avant d'activer son profil technicien.")})

    class Meta:
        verbose_name = _("Technicien")
        verbose_name_plural = _("Techniciens")
        permissions = [
            ('access_technician_portal', _("Peut utiliser l'interface technicien")),
        ]


# Statuts d'une intervention pas encore démarrée, fixés par le système selon le technicien.
NOT_STARTED = ('pending', 'planned')
# Seule une intervention sans données terrain se supprime : pas démarrée, ou annulée
# (on n'annule qu'avant le démarrage). En cours ou clôturée, elle reste dans l'historique.
DELETABLE_STATUSES = NOT_STARTED + ('canceled',)
# Interventions qui attendent encore leur technicien : on ne lui retire pas son rôle.
OPEN_ASSIGNED_STATUSES = ('planned', 'in_progress')


HEX_COLOR = RegexValidator(r'^#[0-9a-fA-F]{6}$', _("Couleur au format #RRGGBB."))


class TicketType(models.Model):
    """
    Type d'intervention (maintenance préventive, dépannage, urgence, travaux d'un chantier…), géré dans les
    Paramètres. Le ticket garde le code du type (MaintenanceTicket.type) ; les modules créent les leurs par
    maintenance.interne.type_intervention(). Un type utilisé ou créé par un module ne se supprime pas.
    """
    code = models.SlugField(max_length=50, unique=True, verbose_name=_("Code"),
                            help_text=_("Identifiant stable, gardé par les tickets (ex. : repair)."))
    label_fr = models.CharField(max_length=100, verbose_name=_("Libellé (FR)"))
    label_nl = models.CharField(max_length=100, blank=True, verbose_name=_("Libellé (NL)"))
    label_en = models.CharField(max_length=100, blank=True, verbose_name=_("Libellé (EN)"))
    label_ar = models.CharField(max_length=100, blank=True, verbose_name=_("Libellé (AR)"))
    color = models.CharField(max_length=7, default='#93c5fd', validators=[HEX_COLOR], verbose_name=_("Couleur"),
                             help_text=_("Bandeau des tuiles dans les plannings."))
    selectable = models.BooleanField(default=True, verbose_name=_("Proposé dans l'écran Intervention"),
                                     help_text=_("Sinon, seul le module qui l'utilise crée ce type de ticket."))
    allows_overlap = models.BooleanField(default=False, verbose_name=_("Peut chevaucher le planning"),
                                         help_text=_("Comme une urgence : placé même sur un créneau occupé, "
                                                     "avec un avertissement."))
    module = models.CharField(max_length=100, blank=True, editable=False, verbose_name=_("Créé par le module"))
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))
    position = models.PositiveIntegerField(default=0, verbose_name=_("Ordre"))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'pk']
        verbose_name = _("Type d'intervention")
        verbose_name_plural = _("Types d'intervention")

    def __str__(self):
        return self.label

    @property
    def label(self):
        """Libellé dans la langue de l'utilisateur, en français à défaut."""
        language = (get_language() or 'fr')[:2]
        return getattr(self, f'label_{language}', '') or self.label_fr

    @property
    def is_used(self):
        return MaintenanceTicket.objects.filter(type=self.code).exists()

    @property
    def is_deletable(self):
        return not self.module and not self.is_used


# Types lus très souvent (libellé et couleur de chaque ticket) : gardés en mémoire quelques secondes par
# processus, vidés à chaque enregistrement dans ce processus.
_TYPES_CACHE = {'at': 0.0, 'types': None}
TYPES_CACHE_SECONDS = 30


def ticket_types():
    """Tous les types d'intervention (actifs ou non), par code."""
    now = time.monotonic()
    if _TYPES_CACHE['types'] is None or now - _TYPES_CACHE['at'] > TYPES_CACHE_SECONDS:
        _TYPES_CACHE['types'] = {t.code: t for t in TicketType.objects.all()}
        _TYPES_CACHE['at'] = now
    return _TYPES_CACHE['types']


def clear_ticket_types_cache(*args, **kwargs):
    _TYPES_CACHE['types'] = None


def ticket_type_allows_overlap(code):
    """Vrai si ce type peut chevaucher le planning d'un technicien (ex. : urgence)."""
    ticket_type = ticket_types().get(code)
    return bool(ticket_type and ticket_type.allows_overlap)


post_save.connect(clear_ticket_types_cache, sender=TicketType, dispatch_uid='ticket_types_cache_save')
post_delete.connect(clear_ticket_types_cache, sender=TicketType, dispatch_uid='ticket_types_cache_delete')


class MaintenanceTicket(models.Model):
    """
    Ticket d'intervention lié à un équipement et un technicien.
    Synchronisé avec django-scheduler.
    """
    STATUS_CHOICES = [
        ("pending", _("En attente")),
        ("planned", _("Planifié")),
        ("in_progress", _("En cours")),
        ("to_reschedule", _("À replanifier")),
        ("done", _("Terminé")),
        ("canceled", _("Annulé")),
    ]

    KIND_CHOICES = [
        ("individual", _("Individuelle")),
        ("team", _("Équipe")),
    ]

    # Lieu de l'intervention, toujours renseigné. L'équipement est facultatif (réparation, service sur
    # site, travaux d'un module comme Chantiers) ; s'il est choisi, il appartient à ce lieu.
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name="maintenance_tickets", verbose_name=_("Lieu"))
    equipment = models.ForeignKey(Equipment, null=True, blank=True, on_delete=models.PROTECT, related_name="maintenance_tickets", verbose_name=_("Équipement"))
    # Individuelle : un technicien (champ technician). Équipe : plusieurs techniciens (TeamMember),
    # chacun avec sa session ; le champ technician reste vide.
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="individual", verbose_name=_("Type de ticket"))
    technician = models.ForeignKey(Technician, null=True, blank=True, on_delete=models.PROTECT, related_name="tickets", verbose_name=_("Technicien"))
    # Code d'un type d'intervention (TicketType, géré dans les Paramètres).
    type = models.CharField(max_length=50, default="maintenance", verbose_name=_("Type d'intervention"))

    # Planification
    planned_start = models.DateTimeField(verbose_name=_("Début prévu"))
    planned_end = models.DateTimeField(verbose_name=_("Fin prévue"))

    # Réalisation (Terrain)
    effective_start = models.DateTimeField(null=True, blank=True, verbose_name=_("Début réel"))
    effective_end = models.DateTimeField(null=True, blank=True, verbose_name=_("Fin réelle"))

    # Géolocalisation
    start_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name=_("Latitude de début"))
    start_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name=_("Longitude de début"))

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", verbose_name=_("Statut"))
    description = models.TextField(blank=True, verbose_name=_("Description du problème / travail"))
    intervention_report = models.TextField(blank=True, verbose_name=_("Rapport d'intervention"))
    
    # Lien avec django-scheduler
    event = models.OneToOneField(Event, null=True, blank=True, on_delete=models.SET_NULL, related_name="maintenance_ticket", verbose_name=_("Événement calendrier"))

    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Date de création"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Date de mise à jour"))

    def get_type_display(self):
        """Libellé du type d'intervention (table des types), le code à défaut."""
        ticket_type = ticket_types().get(self.type)
        return ticket_type.label if ticket_type else self.type

    @property
    def type_color(self):
        ticket_type = ticket_types().get(self.type)
        return ticket_type.color if ticket_type else '#94a3b8'

    def clean(self):
        """Vérifie que les fins prévue et réelle suivent les débuts correspondants."""
        super().clean()
        errors = {}
        if self.planned_start and self.planned_end:
            if self.planned_end <= self.planned_start:
                errors['planned_end'] = _("La date de fin prévue doit être postérieure à la date de début prévue.")

        if self.effective_start and self.effective_end:
            if self.effective_end <= self.effective_start:
                errors['effective_end'] = _("La date de fin réelle doit être postérieure à la date de début réelle.")

        if self.equipment_id and self.building_id and self.equipment.building_id != self.building_id:
            errors['equipment'] = _("Cet équipement n'appartient pas au lieu choisi.")

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """
        Tant que l'intervention n'a pas démarré, son statut découle de l'assignation :
        « Planifié » avec un technicien, « En attente » sans. Les statuts terrain
        (en cours, terminé, à replanifier) et l'annulation ne sont jamais recalculés.
        Sans lieu, le ticket prend celui de son équipement (API, anciens écrans).
        """
        if not self.building_id and self.equipment_id:
            self.building_id = self.equipment.building_id
        if self.status in NOT_STARTED:
            self.status = 'planned' if self.technician_id or self.has_team else 'pending'
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and 'technician' in update_fields:
                kwargs['update_fields'] = {*update_fields, 'status'}
        super().save(*args, **kwargs)

    @property
    def subject(self):
        """Ce sur quoi porte l'intervention : l'équipement, sinon le lieu."""
        if self.equipment_id:
            return self.equipment.name
        return self.building.name if self.building_id else ""

    @property
    def is_team(self):
        """Vrai pour une intervention d'équipe (plusieurs techniciens, une session chacun)."""
        return self.kind == 'team'

    @property
    def has_team(self):
        """Vrai pour une intervention d'équipe qui a au moins un technicien."""
        return self.is_team and self.pk is not None and self.members.exists()

    def assigned_technicians(self):
        """Techniciens de l'intervention : le technicien, ou les membres de l'équipe."""
        if self.is_team:
            return [member.technician for member in self.members.select_related('technician__user')]
        return [self.technician] if self.technician_id else []

    @property
    def is_deletable(self):
        """Vrai si l'intervention peut être supprimée : pas démarrée, ou annulée."""
        return self.status in DELETABLE_STATUSES

    def __str__(self):
        return f"Ticket #{self.id} - {self.subject} ({self.get_status_display()})"

    class Meta:
        verbose_name = _("Ticket de Maintenance")
        verbose_name_plural = _("Tickets de Maintenance")
        permissions = [
            ('assign_ticket', _("Peut assigner ou réassigner une intervention")),
            ('close_ticket', _("Peut clôturer une intervention d'équipe")),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(planned_end__gt=models.F("planned_start")),
                name="ticket_planned_end_after_planned_start",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(effective_start__isnull=True)
                    | models.Q(effective_end__isnull=True)
                    | models.Q(effective_end__gt=models.F("effective_start"))
                ),
                name="ticket_effective_end_after_effective_start",
            ),
        ]


class InterventionPhoto(models.Model):
    """
    Photo rattachée à une intervention (preuve terrain : avant / pendant / après).
    Alimentée par le technicien depuis le terrain ou par un gestionnaire.
    """
    PHASE_CHOICES = [
        ("before", _("Avant intervention")),
        ("during", _("Pendant intervention")),
        ("after", _("Après intervention")),
    ]

    ticket = models.ForeignKey(
        MaintenanceTicket,
        on_delete=models.CASCADE,
        related_name="photos",
        verbose_name=_("Intervention"),
    )
    image = models.ImageField(upload_to="interventions/%Y/%m/", verbose_name=_("Photo"))
    caption = models.CharField(max_length=255, blank=True, verbose_name=_("Légende"))
    phase = models.CharField(max_length=20, choices=PHASE_CHOICES, default="during", verbose_name=_("Moment"))
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="intervention_photos",
        verbose_name=_("Ajoutée par"),
    )
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Date d'ajout"))

    def __str__(self):
        return f"Photo #{self.id} - Intervention #{self.ticket_id}"

    class Meta:
        verbose_name = _("Photo d'intervention")
        verbose_name_plural = _("Photos d'intervention")
        ordering = ["uploaded_at"]


class TeamMember(models.Model):
    """
    Technicien d'une intervention d'équipe et sa session : ses périodes de travail (WorkPeriod)
    et, quand il a arrêté, l'heure de son départ. Le ticket se clôture quand plus personne n'est
    au travail ni en pause.
    """
    ticket = models.ForeignKey(MaintenanceTicket, on_delete=models.CASCADE, related_name="members", verbose_name=_("Intervention"))
    technician = models.ForeignKey(Technician, on_delete=models.PROTECT, related_name="team_memberships", verbose_name=_("Technicien"))
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Arrêt de la session"))

    def __str__(self):
        return f"{self.technician} - Intervention #{self.ticket_id}"

    class Meta:
        verbose_name = _("Membre de l'équipe")
        verbose_name_plural = _("Membres de l'équipe")
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["ticket", "technician"], name="team_member_unique_technician"),
        ]


class WorkPeriod(models.Model):
    """
    Période de travail d'un technicien dans une intervention d'équipe (entre un démarrage ou une
    reprise et une pause ou un arrêt). Une heure saisie après coup est marquée « déclarée ».
    """
    member = models.ForeignKey(TeamMember, on_delete=models.CASCADE, related_name="periods", verbose_name=_("Membre"))
    started_at = models.DateTimeField(verbose_name=_("Début"))
    ended_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Fin"))
    start_declared = models.BooleanField(default=False, verbose_name=_("Début déclaré"))
    end_declared = models.BooleanField(default=False, verbose_name=_("Fin déclarée"))
    start_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name=_("Latitude de début"))
    start_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name=_("Longitude de début"))
    # Moments réels des saisies, pour comparer avec une heure déclarée.
    started_recorded_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Début enregistré le"))
    ended_recorded_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Fin enregistrée le"))
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", verbose_name=_("Fin saisie par"),
    )

    class Meta:
        verbose_name = _("Période de travail")
        verbose_name_plural = _("Périodes de travail")
        ordering = ["started_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ended_at__isnull=True) | models.Q(ended_at__gt=models.F("started_at")),
                name="work_period_end_after_start",
            ),
        ]


class TicketComment(models.Model):
    """Commentaire d'un technicien ou d'un gestionnaire sur une intervention (nom, date et heure)."""
    ticket = models.ForeignKey(MaintenanceTicket, on_delete=models.CASCADE, related_name="comments", verbose_name=_("Intervention"))
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name="ticket_comments", verbose_name=_("Auteur"),
    )
    text = models.TextField(verbose_name=_("Commentaire"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Date"))

    class Meta:
        verbose_name = _("Commentaire d'intervention")
        verbose_name_plural = _("Commentaires d'intervention")
        ordering = ["created_at", "pk"]


@receiver(post_delete, sender=InterventionPhoto)
def delete_intervention_photo_file(sender, instance, **kwargs):
    """Supprime le fichier physique lorsque la photo est retirée."""
    if instance.image:
        instance.image.delete(save=False)


# --- SIGNALS POUR SYNCHRONISATION CALENDRIER ---

@receiver(post_save, sender=MaintenanceTicket)
def sync_maintenance_event(sender, instance, created, **kwargs):
    """
    Tient à jour les événements du ticket :
    - l'événement global (créneau prévu), toujours dans le calendrier global ;
    - sa copie dans le calendrier du technicien assigné, ou de chaque technicien de l'équipe
      (heures réelles dès qu'elles existent).
    Retirer ou changer le technicien supprime la copie chez l'ancien.
    """
    fields = ticket_event_fields(instance)

    global_calendar = get_global_calendar()
    if created or not instance.event:
        event = Event.objects.create(
            start=instance.planned_start, end=instance.planned_end, calendar=global_calendar, **fields
        )
        EventRelation.objects.create_relation(event, instance, TICKET)
        # On met à jour l'instance sans redéclencher le signal
        MaintenanceTicket.objects.filter(pk=instance.pk).update(event=event)
        instance.event = event
    else:
        _update_event(instance.event, instance.planned_start, instance.planned_end, global_calendar, fields)

    sync_technician_copies(instance, fields)


def technician_copy_bounds(ticket):
    """
    Créneau de la copie de l'intervention dans le calendrier de chaque technicien : {technicien: (début, fin)}.
    Rien pour une intervention annulée ou sans technicien.
    """
    if ticket.status == 'canceled':
        return {}
    if ticket.is_team:
        return {
            member.technician: member_event_bounds(ticket, member)
            for member in ticket.members.select_related('technician__user').prefetch_related('periods')
        }
    if ticket.technician_id is None:
        return {}
    return {ticket.technician: ticket_event_bounds(ticket)}


def sync_technician_copies(ticket, fields=None):
    """
    Met les copies de l'événement dans les calendriers des techniciens en accord avec le ticket :
    une copie par technicien (ses heures à lui pour une équipe), aucune chez un technicien retiré.
    """
    if fields is None:
        fields = ticket_event_fields(ticket)
    copies = assignment_events(ticket)
    wanted = {get_technician_calendar(technician).pk: bounds for technician, bounds in technician_copy_bounds(ticket).items()}
    removed = copies.exclude(calendar_id__in=wanted)
    if removed.exists():
        removed.delete()
        forget_assignment(ticket, keep=[technician.user_id for technician in ticket.assigned_technicians()])
    existing = {copy.calendar_id: copy for copy in copies.filter(calendar_id__in=wanted)}
    newly_assigned = []
    for calendar_id, (start, end) in wanted.items():
        copy = existing.get(calendar_id)
        if copy:
            _update_event(copy, start, end, copy.calendar, fields)
        else:
            copy = Event.objects.create(start=start, end=end, calendar_id=calendar_id, **fields)
            EventRelation.objects.create_relation(copy, ticket, ASSIGNMENT)
            newly_assigned.append(calendar_id)
    if newly_assigned and ticket.status in ('planned', 'in_progress'):
        technicians = [t for t in technician_copy_bounds(ticket) if get_technician_calendar(t).pk in newly_assigned]
        from django.db import transaction
        transaction.on_commit(lambda: notify_assignment(ticket, technicians))


def forget_assignment(ticket, keep=()):
    """Retire la notification d'assignation des techniciens qui n'ont plus accès à l'intervention (sauf `keep`)."""
    from django.urls import reverse
    from notifications.interne import retirer
    retirer(reverse('technician_ticket_detail', args=[ticket.pk]), sauf=keep)


def notify_assignment(ticket, technicians):
    """Cloche du technicien : une intervention vient de lui être assignée (dans sa langue, lien vers sa fiche)."""
    from django.urls import reverse
    from django.utils import translation
    from notifications.interne import notifier
    url = reverse('technician_ticket_detail', args=[ticket.pk])
    place = ticket.building.name if ticket.building_id else ''
    when = timezone.localtime(ticket.planned_start).strftime('%d/%m %H:%M') if ticket.planned_start else ''
    for technician in technicians:
        if not technician.user_id:
            continue
        with translation.override(technician.user.language or 'fr'):
            notifier([technician.user_id], str(_("Nouvelle intervention #%(id)s") % {'id': ticket.pk}),
                     body=' · '.join(part for part in (when, place, ticket.subject) if part),
                     url=url, kind='assignment', module='')


def ticket_event_fields(ticket):
    """Titre et description des événements d'un ticket (statut et technicien ou équipe)."""
    status_label = ticket.get_status_display().upper()
    technicians = ", ".join(str(technician) for technician in ticket.assigned_technicians()) or "None"
    return {
        'title': f"[{status_label}] INT-{ticket.id}: {ticket.subject}",
        'description': f"Type: {ticket.get_type_display()}\nTechnicien: {technicians}\nStatut: {status_label}",
    }


def _update_event(event, start, end, calendar, fields):
    """Applique créneau, calendrier, titre et description à un événement existant."""
    event.start, event.end, event.calendar = start, end, calendar
    for name, value in fields.items():
        setattr(event, name, value)
    event.save()

@receiver(post_delete, sender=MaintenanceTicket)
def delete_maintenance_event(sender, instance, **kwargs):
    """
    Supprime l'événement global, la copie du technicien et les notifications lors de la suppression d'un ticket.
    """
    forget_assignment(instance)
    assignment_events(instance).delete()
    if instance.event:
        instance.event.delete()

# --- SIGNALS POUR CALENDRIERS TECHNICIENS ---

@receiver(post_save, sender=Technician)
def create_technician_calendar(sender, instance, created, **kwargs):
    """
    Donne à chaque nouveau technicien son propre calendrier.
    """
    if created:
        get_technician_calendar(instance)

@receiver(pre_delete, sender=Technician)
def delete_technician_calendar(sender, instance, **kwargs):
    """
    Supprime le calendrier d'un technicien et ses copies d'événements. Les événements du
    calendrier global restent : les tickets pourront être réassignés.
    """
    Calendar.objects.get_calendars_for_object(instance, distinction=OWNER).delete()

# --- SIGNALS POUR PROFILS TECHNICIENS ---

@receiver(pre_save, sender=settings.AUTH_USER_MODEL)
def remember_previous_state(sender, instance, **kwargs):
    """Retient si le compte était, avant la modification, un intervenant terrain en service (False à la création)."""
    previous = sender.objects.filter(pk=instance.pk).first() if instance.pk else None
    instance._was_working_technician = bool(previous and previous.is_working_technician)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_technician_profile(sender, instance, created, **kwargs):
    """
    Tient le profil Technicien à jour : créé pour un intervenant terrain, désactivé (jamais supprimé) quand
    le compte perd ce statut, est désactivé ou supprimé, pour que ses interventions passées gardent
    son nom. Réactivé quand le compte redevient un intervenant terrain en service ; une désactivation du
    profil faite à la main, compte inchangé, est respectée.
    """
    if instance.is_working_technician:
        technician, profile_created = Technician.objects.get_or_create(user=instance)
        if not profile_created and not technician.is_active and not getattr(instance, '_was_working_technician', True):
            technician.is_active = True
            technician.save(update_fields=['is_active'])
    else:
        from activity.recorder import tracked_update
        tracked_update(Technician.objects.filter(user=instance, is_active=True), is_active=False)
