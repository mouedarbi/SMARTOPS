"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Ligne du journal d'activité : modèle LogEntry de django-auditlog, complété (AUDITLOG_LOGENTRY_MODEL).
"""

from auditlog.models import AbstractLogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.translation import gettext_lazy as _

from accounts.audit import SYSTEM_LABEL, current_actor


class ActivityEntry(AbstractLogEntry):
    """
    Une action : créations, modifications et suppressions écrites par django-auditlog (`event` vide), autres
    événements écrits par activity.recorder. Le nom de l'auteur et celui de l'élément sont copiés : la ligne reste
    lisible après leur suppression. Lecture seule : aucun écran ne modifie ni n'efface une ligne.
    """
    LOGIN = 'login'
    LOGIN_FAILED = 'login_failed'
    LOGOUT = 'logout'
    PASSWORD = 'password'
    RIGHTS_ADDED = 'rights_added'
    RIGHTS_REMOVED = 'rights_removed'
    EVENT_CHOICES = (
        (LOGIN, _("Connexion")),
        (LOGIN_FAILED, _("Échec de connexion")),
        (LOGOUT, _("Déconnexion")),
        (PASSWORD, _("Mot de passe changé")),
        (RIGHTS_ADDED, _("Droits ajoutés")),
        (RIGHTS_REMOVED, _("Droits retirés")),
    )

    event = models.CharField(max_length=20, choices=EVENT_CHOICES, blank=True, db_index=True,
                             verbose_name=_("Événement"))
    actor_label = models.CharField(max_length=150, blank=True, verbose_name=_("Auteur (libellé)"))

    class Meta:
        verbose_name = _("Journal d'activité")
        verbose_name_plural = _("Journal d'activité")
        get_latest_by = 'timestamp'
        ordering = ['-timestamp', '-id']
        default_permissions = ('view',)

    def complete(self):
        """Auteur (accounts.audit, sauf s'il est déjà fixé), nom du compte sans son rôle, suppression logique."""
        about_user = self.content_type_id == ContentType.objects.get_for_model(get_user_model()).pk
        if self.actor is None and self.event != self.LOGIN_FAILED:
            self.actor = current_actor()
            self.actor_label = self.actor_label or (self.actor.get_username() if self.actor else SYSTEM_LABEL)
        elif self.actor is not None:
            self.actor_label = self.actor.get_username()
        if about_user and not self.event:
            # « martin (Technicien) » : à la création, le rôle n'est pas encore attribué ; seul le nom est sûr.
            self.object_repr = self.object_repr.split(' (')[0]
            if self.action == self.Action.UPDATE and list((self.changes or {}).get('is_deleted', ())) == ['False', 'True']:
                self.action = self.Action.DELETE
            elif self.action == self.Action.DELETE and self.actor and self.actor.pk == self.object_id:
                self.actor = None  # compte qui s'efface lui-même : seul son nom peut être gardé

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.complete()
        super().save(*args, **kwargs)
