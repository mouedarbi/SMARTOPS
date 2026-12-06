"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Chantier : travaux sur un lieu pour un client (donneur d'ordre), sur plusieurs jours,
              avec ses documents. Un chantier ne se supprime pas : il sert de preuve (registre BOSEC).
"""

import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from inventory.models import Building, Client

REFERENCE_PREFIX = "CH"


class Chantier(models.Model):
    """
    Un chantier : le client qui commande les travaux et le lieu où ils se font.
    Le lieu appartient à un client de l'inventaire (le propriétaire du site), qui peut être
    différent du donneur d'ordre (ex. : entreprise HVAC qui sous-traite le calfeutrement).
    """
    STATUS_CHOICES = (
        ('preparation', _("En préparation")),
        ('in_progress', _("En cours")),
        ('works_done', _("Travaux terminés")),
        ('received', _("Réceptionné")),
    )
    # Changements de statut permis depuis la fiche : action -> (statuts de départ, statut d'arrivée).
    # « Réceptionné » viendra avec le dossier de réception.
    TRANSITIONS = {
        'start': (('preparation',), 'in_progress'),
        'finish': (('in_progress',), 'works_done'),
        'reopen': (('works_done',), 'in_progress'),
    }

    reference = models.CharField(max_length=20, unique=True, editable=False, verbose_name=_("Référence"))
    name = models.CharField(max_length=255, verbose_name=_("Nom du chantier"))
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='chantiers',
                               verbose_name=_("Client (donneur d'ordre)"))
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name='chantiers', verbose_name=_("Lieu"))
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='preparation', verbose_name=_("Statut"))
    bosec = models.BooleanField(default=False, verbose_name=_("Sous marque BOSEC"))
    expert_name = models.CharField(max_length=255, blank=True, verbose_name=_("Expert"),
                                   help_text=_("Personne qui choisit les méthodes d'obturation."))
    site_contact_name = models.CharField(max_length=255, blank=True, verbose_name=_("Contact sur place"))
    site_contact_phone = models.CharField(max_length=50, blank=True, verbose_name=_("Téléphone du contact"))
    planned_start = models.DateField(null=True, blank=True, verbose_name=_("Début prévu"))
    planned_end = models.DateField(null=True, blank=True, verbose_name=_("Fin prévue"))
    description = models.TextField(blank=True, verbose_name=_("Notes de visite"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Créé le"))
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='chantiers_created', verbose_name=_("Créé par"))
    status_changed_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Statut modifié le"))

    class Meta:
        ordering = ['-created_at', '-pk']
        verbose_name = _("Chantier")
        verbose_name_plural = _("Chantiers")

    def __str__(self):
        return f"{self.reference} – {self.name}"

    def clean(self):
        super().clean()
        if self.planned_start and self.planned_end and self.planned_end < self.planned_start:
            raise ValidationError({'planned_end': _("La fin prévue ne peut pas précéder le début prévu.")})

    @property
    def is_locked(self):
        """Réceptionné : plus de modification."""
        return self.status == 'received'

    def allowed_actions(self):
        return [action for action, (sources, _target) in self.TRANSITIONS.items() if self.status in sources]

    def apply_action(self, action):
        """Change le statut selon TRANSITIONS ; ValueError si l'action n'est pas permise."""
        sources, target = self.TRANSITIONS.get(action, ((), None))
        if self.status not in sources:
            raise ValueError(action)
        self.status = target
        self.status_changed_at = timezone.now()
        self.save(update_fields=['status', 'status_changed_at'])

    @classmethod
    def next_reference(cls, year):
        """Référence suivante de l'année : CH-2026-001, CH-2026-002…"""
        prefix = f"{REFERENCE_PREFIX}-{year}-"
        last = (cls.objects.filter(reference__startswith=prefix)
                .order_by('-reference').values_list('reference', flat=True).first())
        number = int(last.rsplit('-', 1)[1]) + 1 if last else 1
        return f"{prefix}{number:03d}"

    def save(self, *args, **kwargs):
        if self.reference:
            return super().save(*args, **kwargs)
        # Deux créations simultanées peuvent viser le même numéro : on réessaie avec le suivant.
        for _attempt in range(5):
            self.reference = self.next_reference(timezone.localdate().year)
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                self.reference = ''
        raise IntegrityError("reference")


def chantier_document_path(instance, filename):
    return f"chantiers/{instance.chantier_id}/documents/{filename}"


class ChantierDocument(models.Model):
    """Document du chantier : plan, cahier des charges, document du client…"""
    chantier = models.ForeignKey(Chantier, on_delete=models.PROTECT, related_name='documents', verbose_name=_("Chantier"))
    title = models.CharField(max_length=255, verbose_name=_("Titre"))
    file = models.FileField(upload_to=chantier_document_path, verbose_name=_("Fichier"))
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Ajouté le"))
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name=_("Ajouté par"))

    class Meta:
        ordering = ['-uploaded_at', '-pk']
        verbose_name = _("Document du chantier")
        verbose_name_plural = _("Documents du chantier")

    def __str__(self):
        return self.title

    @property
    def filename(self):
        return os.path.basename(self.file.name)


FIRE_RATINGS = ('EI 15', 'EI 30', 'EI 45', 'EI 60', 'EI 90', 'EI 120', 'EI 180', 'EI 240')


class FirestopSystem(models.Model):
    """
    Système du catalogue : un produit ou une solution de calfeutrement d'un fabricant
    (ex. : Flamro – Flammotect – 2x60mm). Archivé : plus proposé, reste lisible sur les relevés et les points.
    """
    CATEGORY_CHOICES = (
        ('mortar', _("Mortier")),
        ('sealant', _("Mastic")),
        ('foam', _("Mousse")),
        ('collar', _("Collier")),
        ('sleeve', _("Manchon")),
        ('pillow', _("Coussin")),
        ('coating', _("Revêtement")),
        ('board', _("Panneau")),
        ('insulation', _("Isolation")),
        ('other', _("Autre")),
    )

    manufacturer = models.CharField(max_length=100, verbose_name=_("Fabricant"))
    name = models.CharField(max_length=150, verbose_name=_("Produit"))
    variant = models.CharField(max_length=150, blank=True, verbose_name=_("Variante"),
                               help_text=_("Ex. : 2x60mm, joint, Easy Seal."))
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='other', verbose_name=_("Catégorie"))
    eta_reference = models.CharField(max_length=100, blank=True, verbose_name=_("Référence ETA"))
    fire_ratings = models.JSONField(default=list, blank=True, verbose_name=_("Classements possibles"))
    notes = models.TextField(blank=True, verbose_name=_("Remarques"))
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Créé le"))

    class Meta:
        ordering = ['manufacturer', 'name', 'variant']
        verbose_name = _("Système coupe-feu")
        verbose_name_plural = _("Systèmes coupe-feu")
        constraints = [
            models.UniqueConstraint(fields=['manufacturer', 'name', 'variant'], name='unique_firestop_system'),
        ]

    def __str__(self):
        return " – ".join(part for part in (self.manufacturer, self.name, self.variant) if part)

    def current_documents(self, on=None):
        """
        Document en vigueur par type à une date (aujourd'hui par défaut) : la version la plus
        récente dont la date de version n'est pas postérieure. Liste triée par type.
        """
        on = on or timezone.localdate()
        current = {}
        for document in self.documents.filter(valid_from__lte=on).order_by('kind', '-valid_from', '-pk'):
            current.setdefault(document.kind, document)
        order = [kind for kind, _label in SystemDocument.KIND_CHOICES]
        return sorted(current.values(), key=lambda d: order.index(d.kind))


def system_document_path(instance, filename):
    return f"catalogue/{instance.system_id}/{instance.kind}/{filename}"


class SystemDocument(models.Model):
    """
    Document d'un système, daté par sa version. Une nouvelle version s'ajoute à côté de l'ancienne :
    un relevé ou un point garde le document en vigueur à sa date.
    """
    KIND_CHOICES = (
        ('tds', _("Fiche technique")),
        ('ads', _("Fiche d'application")),
        ('dop', _("Déclaration de performance (DoP)")),
        ('ce', _("Certificat CE")),
        ('eta', _("ETA")),
        ('method', _("Mode opératoire")),
        ('procedure', _("Procédure de mise en œuvre")),
        ('other', _("Autre")),
    )

    system = models.ForeignKey(FirestopSystem, on_delete=models.PROTECT, related_name='documents', verbose_name=_("Système"))
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, verbose_name=_("Type de document"))
    title = models.CharField(max_length=255, blank=True, verbose_name=_("Titre"))
    file = models.FileField(upload_to=system_document_path, verbose_name=_("Fichier"))
    valid_from = models.DateField(default=timezone.localdate, verbose_name=_("Version du"))
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Ajouté le"))
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name=_("Ajouté par"))

    class Meta:
        ordering = ['kind', '-valid_from', '-pk']
        verbose_name = _("Document de système")
        verbose_name_plural = _("Documents de système")

    def __str__(self):
        return self.title or self.get_kind_display()

    @property
    def filename(self):
        return os.path.basename(self.file.name)
