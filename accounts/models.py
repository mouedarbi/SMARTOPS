"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.4
Description : Modèle utilisateur personnalisé avec gestion du soft-delete et contraintes d'intégrité.
              Les droits viennent des groupes et des permissions Django ; le rôle de l'application mobile
              (`role`) en est calculé (chantier « Permissions », phase 11, décision F2).
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _, ngettext

# Rôle de l'application mobile → libellé (valeurs du contrat D5 : jamais d'autre valeur).
ROLE_LABELS = {'admin': _('Administrateur'), 'manager': _('Gestionnaire'), 'technician': _('Technicien')}


def give_default_role(user, role):
    """
    Place `user` dans le groupe par défaut de `role` ('admin', 'manager' ou 'technician'). Sans trace dans
    l'historique : c'est la création du compte (comme l'ancienne synchronisation P1).
    """
    from django.contrib.auth.models import Group
    from accounts import audit
    from accounts.permissions import ROLE_GROUPS
    if role not in ROLE_GROUPS:
        raise ValueError(f"Rôle inconnu : {role!r}")
    with audit.history_suppressed():
        user.groups.add(Group.objects.get(name=ROLE_GROUPS[role]))


class CustomUserManager(UserManager):
    """
    `role` : rôle par défaut du compte créé (groupe Administrateur, Gestionnaire ou Technicien ; 'technician' rend
    aussi intervenant terrain, sauf valeur explicite de is_field_worker). Par défaut : 'technician' pour
    create_user (comportement historique), 'admin' pour create_superuser (décision P3). None : aucun groupe.
    """

    def create_user(self, username, email=None, password=None, role='technician', **extra_fields):
        extra_fields.setdefault('is_field_worker', role == 'technician')
        user = super().create_user(username, email, password, **extra_fields)
        if role is not None:
            give_default_role(user, role)
        return user

    def create_superuser(self, username, email=None, password=None, role='admin', **extra_fields):
        extra_fields.setdefault('is_field_worker', role == 'technician')
        user = super().create_superuser(username, email, password, **extra_fields)
        if role is not None:
            give_default_role(user, role)
        return user


class CustomUser(AbstractUser):
    """
    Utilisateur SMARTOPS : droits par groupes et permissions Django, statut « intervenant terrain », suppression
    logique qui conserve l'historique.
    """
    # Langue de l'interface choisie par l'utilisateur (français par défaut).
    language = models.CharField(
        max_length=5,
        choices=settings.LANGUAGES,
        default='fr',
        verbose_name=_("Langue"),
    )
    is_deleted = models.BooleanField(
        default=False, 
        verbose_name=_("Est supprimé")
    )
    deleted_at = models.DateTimeField(
        null=True, 
        blank=True, 
        verbose_name=_("Date de suppression")
    )
    # Indépendant des droits (décision D4bis) : pilote le profil Technicien (interventions assignables).
    is_field_worker = models.BooleanField(
        default=False,
        verbose_name=_("Intervenant terrain"),
        help_text=_("Peut recevoir des interventions (profil Technicien)."),
    )

    objects = CustomUserManager()

    @property
    def is_working_technician(self):
        """Vrai pour un intervenant terrain dont le compte est actif et non supprimé : il reçoit des interventions."""
        return self.is_field_worker and self.is_active and not self.is_deleted

    @property
    def role(self):
        """
        Rôle fourni à l'application mobile (jeton JWT, /auth/me/), calculé à partir des groupes (décision F2) :
        Administrateur → 'admin', sinon Gestionnaire → 'manager', sinon 'technician'. Les droits temporaires
        n'en changent pas (D14). N'autorise rien : les droits sont les permissions.
        """
        from accounts.permissions import GROUP_ADMINISTRATOR, GROUP_MANAGER
        names = {group.name for group in self.groups.all()} if self.pk else set()
        if GROUP_ADMINISTRATOR in names:
            return 'admin'
        if GROUP_MANAGER in names:
            return 'manager'
        return 'technician'

    def get_role_display(self):
        return ROLE_LABELS[self.role]

    def open_ticket_count(self):
        """Interventions planifiées ou en cours assignées à ce compte (via son profil technicien)."""
        from maintenance.models import OPEN_ASSIGNED_STATUSES, MaintenanceTicket
        from maintenance.team import assigned_to
        technician = getattr(self, 'technician_profile', None) if self.pk else None
        if technician is None:
            return 0
        return MaintenanceTicket.objects.filter(assigned_to(technician), status__in=OPEN_ASSIGNED_STATUSES).count()

    def clean(self):
        """
        Un intervenant terrain qui a encore des interventions planifiées ou en cours garde ce statut et son compte
        actif : il faut d'abord les réassigner (sinon elles resteraient bloquées).
        """
        super().clean()
        if not self.pk:
            return
        previous = CustomUser.objects.filter(pk=self.pk).values('is_field_worker').first()
        if not previous or not previous['is_field_worker']:
            return
        if self.is_field_worker and self.is_active:
            return
        key = 'is_active' if self.is_field_worker else 'is_field_worker'
        blockers = technician_blockers(self, 'deactivate')
        if blockers:
            raise ValidationError({key: blockers})
        count = self.open_ticket_count()
        if not count:
            return
        if key == 'is_field_worker':
            raise ValidationError({key: ngettext(
                "Cet intervenant a encore %(count)s intervention planifiée ou en cours : réassignez-la avant de lui retirer le statut d'intervenant terrain.",
                "Cet intervenant a encore %(count)s interventions planifiées ou en cours : réassignez-les avant de lui retirer le statut d'intervenant terrain.",
                count,
            ) % {'count': count}})
        raise ValidationError({'is_active': ngettext(
            "Ce technicien a encore %(count)s intervention planifiée ou en cours : réassignez-la avant de désactiver son compte.",
            "Ce technicien a encore %(count)s interventions planifiées ou en cours : réassignez-les avant de désactiver son compte.",
            count,
        ) % {'count': count}})

    def soft_delete(self):
        """
        Suppression logique : le compte est marqué supprimé, daté et désactivé (plus de connexion,
        web ou application). Ses interventions passées gardent son nom. La vue vérifie d'abord
        qu'il n'a plus d'intervention planifiée ou en cours.
        """
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.is_active = False
        self.save()

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    @property
    def initials(self):
        """Initiales pour l'avatar : prénom + nom, sinon les deux premières lettres de l'identifiant."""
        letters = (self.first_name[:1] + self.last_name[:1]) or self.username[:2]
        return letters.upper()

    class Meta:
        verbose_name = _("Utilisateur")
        verbose_name_plural = _("Utilisateurs")
        permissions = [
            ('manage_user_permissions', _("Peut attribuer des groupes et des permissions aux utilisateurs")),
            ('manage_groups', _("Peut créer et modifier les rôles (groupes)")),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(is_deleted=True, deleted_at__isnull=True),
                name="customuser_deleted_at_required_if_deleted",
            )
        ]


def technician_blockers(user, action):
    """Veto des modules avant de supprimer ou désactiver le compte d'un technicien (hook deletion_blockers)."""
    from plugins_system.hooks import deletion_blockers
    technician = getattr(user, 'technician_profile', None) if user.pk else None
    return deletion_blockers(technician, action) if technician is not None else []


class PermissionChange(models.Model):
    """
    Historique des changements de droits (décision D6) : groupes et permissions d'un utilisateur, permissions
    d'un groupe, drapeaux is_superuser / is_staff / is_active. Une ligne par élément ajouté, retiré ou modifié.
    Écrit par accounts.audit (signaux) : ni à la main, ni par l'admin. Les libellés sont copiés, pour que
    l'historique reste lisible après la suppression d'un groupe ou d'une permission.
    """
    USER_GROUP = 'user_group'
    USER_PERMISSION = 'user_permission'
    GROUP_PERMISSION = 'group_permission'
    USER_FLAG = 'user_flag'
    TEMPORARY_GRANT = 'temporary_grant'
    KIND_CHOICES = (
        (USER_GROUP, _("Groupe d'un utilisateur")),
        (USER_PERMISSION, _("Permission d'un utilisateur")),
        (GROUP_PERMISSION, _("Permission d'un groupe")),
        (USER_FLAG, _("Statut d'un utilisateur")),
        (TEMPORARY_GRANT, _("Droit temporaire")),
    )
    ADDED = 'added'
    REMOVED = 'removed'
    CHANGED = 'changed'
    ACTION_CHOICES = ((ADDED, _("Ajout")), (REMOVED, _("Retrait")), (CHANGED, _("Modification")))

    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name=_("Date"))
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='+', verbose_name=_("Auteur"))
    actor_label = models.CharField(max_length=150, verbose_name=_("Auteur (libellé)"))
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, verbose_name=_("Type"))
    action = models.CharField(max_length=10, choices=ACTION_CHOICES, verbose_name=_("Action"))
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='permission_changes', verbose_name=_("Utilisateur concerné"))
    group = models.ForeignKey('auth.Group', null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='+', verbose_name=_("Groupe"))
    target_label = models.CharField(max_length=150, verbose_name=_("Concerné (libellé)"))
    value = models.CharField(max_length=255, verbose_name=_("Élément"))
    old_value = models.BooleanField(null=True, blank=True, verbose_name=_("Ancienne valeur"))
    new_value = models.BooleanField(null=True, blank=True, verbose_name=_("Nouvelle valeur"))

    class Meta:
        verbose_name = _("Changement de droits")
        verbose_name_plural = _("Changements de droits")
        ordering = ['-created_at', '-id']
        default_permissions = ('view',)

    def __str__(self):
        return f"{self.actor_label} : {self.get_action_display()} {self.value} ({self.target_label})"


class TemporaryGrant(models.Model):
    """
    Droit temporaire (décision D14) : un groupe OU une permission accordé à un utilisateur pour la période
    semi-ouverte [starts_at, ends_at). Pris en compte par accounts.backends.TemporaryGrantBackend, sans tâche
    planifiée. Créé et révoqué uniquement par le service accounts.rights (grant_temporary, revoke_temporary) ;
    la seule modification possible est la révocation, définitive.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='temporary_grants',
                             verbose_name=_("Bénéficiaire"))
    group = models.ForeignKey('auth.Group', null=True, blank=True, on_delete=models.CASCADE,
                              related_name='temporary_grants', verbose_name=_("Groupe"))
    permission = models.ForeignKey('auth.Permission', null=True, blank=True, on_delete=models.CASCADE,
                                   related_name='temporary_grants', verbose_name=_("Permission"))
    starts_at = models.DateTimeField(verbose_name=_("Début"))
    ends_at = models.DateTimeField(verbose_name=_("Fin"))
    reason = models.CharField(max_length=255, verbose_name=_("Motif"))
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                   verbose_name=_("Accordé par"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Créé le"))
    revoked_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Révoqué le"))
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name='+', verbose_name=_("Révoqué par"))

    class Meta:
        verbose_name = _("Droit temporaire")
        verbose_name_plural = _("Droits temporaires")
        ordering = ['-starts_at', '-id']
        indexes = [models.Index(fields=['user', 'starts_at', 'ends_at'], name='tempgrant_user_period')]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(group__isnull=False, permission__isnull=True)
                           | models.Q(group__isnull=True, permission__isnull=False)),
                name='tempgrant_group_xor_permission',
            ),
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F('starts_at')),
                                   name='tempgrant_ends_after_start'),
            models.CheckConstraint(condition=~models.Q(reason=''), name='tempgrant_reason_required'),
        ]

    @property
    def granted_label(self):
        if self.group_id:
            return self.group.name
        return f'{self.permission.content_type.app_label}.{self.permission.codename}'

    def __str__(self):
        return f"{self.user} : {self.granted_label} ({self.starts_at:%Y-%m-%d %H:%M} → {self.ends_at:%Y-%m-%d %H:%M})"


class ModuleRightsInitialization(models.Model):
    """
    Droits par défaut d'un module déjà appliqués (accounts.module_rights) : une seule fois par module, à sa première
    installation. Une réinstallation ne les réapplique pas : les droits conservés en base reviennent tels quels.
    """
    app_label = models.CharField(max_length=100, unique=True, verbose_name=_("Module"))
    applied_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Appliqués le"))

    class Meta:
        verbose_name = _("Droits par défaut d'un module")
        verbose_name_plural = _("Droits par défaut des modules")

    def __str__(self):
        return self.app_label
