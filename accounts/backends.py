"""
Fichier : backends.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Backend des droits temporaires (décision D14). N'authentifie jamais : il ajoute aux permissions
              celles des attributions TemporaryGrant actives, c'est-à-dire en cours (starts_at <= maintenant
              < ends_at, heure lue une fois par calcul) et non révoquées. Rien pour un compte anonyme, inactif
              ou supprimé, ni pour une vérification sur un objet. N'accorde jamais la gestion des droits
              (manage_user_permissions, manage_groups), même si on l'ajoute après coup à un groupe accordé.
              Les droits de celui qui a accordé ne sont pas revérifiés : l'attribution vaut jusqu'à son échéance.
              Placé en dernier dans AUTHENTICATION_BACKENDS.
"""

from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.models import Permission
from django.utils import timezone

from accounts.permissions import MANAGE_GROUPS, MANAGE_USER_PERMISSIONS

# Jamais accordées par un droit temporaire (CONCEPTION_D14.md § 5, point 5).
NEVER_TEMPORARY = frozenset((MANAGE_USER_PERMISSIONS, MANAGE_GROUPS))


def _labels(queryset):
    return {f'{app_label}.{codename}'
            for app_label, codename in queryset.values_list('content_type__app_label', 'codename')}


class TemporaryGrantBackend(BaseBackend):

    def authenticate(self, request, **credentials):
        return None

    @staticmethod
    def _eligible(user_obj, obj):
        return (obj is None and user_obj.is_authenticated and user_obj.is_active
                and not getattr(user_obj, 'is_deleted', False))

    def _active_permissions(self, user_obj):
        """{'user': ..., 'group': ...} pour les attributions actives, calculé une fois par objet utilisateur."""
        cache = getattr(user_obj, '_temporary_perm_cache', None)
        if cache is None:
            from accounts.models import TemporaryGrant
            now = timezone.now()
            active = TemporaryGrant.objects.filter(user=user_obj, starts_at__lte=now, ends_at__gt=now,
                                                   revoked_at__isnull=True)
            cache = {
                'user': _labels(Permission.objects.filter(temporary_grants__in=active)) - NEVER_TEMPORARY,
                'group': _labels(Permission.objects.filter(group__temporary_grants__in=active)) - NEVER_TEMPORARY,
            }
            user_obj._temporary_perm_cache = cache
        return cache

    def get_user_permissions(self, user_obj, obj=None):
        if not self._eligible(user_obj, obj):
            return set()
        return set(self._active_permissions(user_obj)['user'])

    def get_group_permissions(self, user_obj, obj=None):
        if not self._eligible(user_obj, obj):
            return set()
        return set(self._active_permissions(user_obj)['group'])

    def get_all_permissions(self, user_obj, obj=None):
        return self.get_user_permissions(user_obj, obj) | self.get_group_permissions(user_obj, obj)

    def has_perm(self, user_obj, perm, obj=None):
        return perm in self.get_all_permissions(user_obj, obj)

    def has_module_perms(self, user_obj, app_label):
        return any(permission.partition('.')[0] == app_label for permission in self.get_all_permissions(user_obj))
