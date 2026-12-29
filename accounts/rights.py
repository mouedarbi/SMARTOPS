"""
Fichier : rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Service de gestion des droits (groupes, permissions, drapeaux d'un utilisateur ; permissions d'un
              groupe), avec les règles anti-escalade. Les écrans et l'admin Django passent par
              check_user_change() / check_group_change() ; chaque refus lève RightsError (un PermissionDenied).
              - gérer les droits d'un utilisateur exige manage_user_permissions ; ceux d'un groupe, manage_groups ;
              - seul un superutilisateur modifie is_superuser ou is_staff ;
              - personne ne modifie ses propres droits (ni son compte, ni un groupe dont il est membre, sauf le
                superutilisateur, dont les droits ne dépendent pas de ses groupes) ;
              - on n'accorde que ce qu'on possède en permanent (permissions directes ou de groupe : les droits
                temporaires ne comptent pas) ;
              - le dernier superutilisateur actif ne perd ni is_superuser ni is_active.
              Les changements sont historisés par accounts.audit, avec l'auteur passé au service.
              Droits temporaires (D14) : grant_temporary / revoke_temporary, mêmes règles, plus : jamais la
              gestion des droits elle-même (permission ou groupe qui la contient), même pour un superutilisateur.
"""

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from accounts import audit
from accounts.audit import acting_as
from accounts.backends import NEVER_TEMPORARY
from accounts.permissions import MANAGE_GROUPS, MANAGE_USER_PERMISSIONS

FLAGS = ('is_superuser', 'is_staff', 'is_active')
SUPERUSER_ONLY_FLAGS = ('is_superuser', 'is_staff')


class RightsError(PermissionDenied):
    """Changement de droits refusé par une règle anti-escalade."""


def _permission(permission):
    if isinstance(permission, Permission):
        return permission
    app_label, codename = permission.split('.')
    return Permission.objects.select_related('content_type').get(content_type__app_label=app_label,
                                                                 codename=codename)


def _label(permission):
    return f'{permission.content_type.app_label}.{permission.codename}'


def _is_active_superuser(user):
    return user.is_active and user.is_superuser and not getattr(user, 'is_deleted', False)


def permanent_permissions(user):
    """Permissions possédées en permanent : directes et de groupe (ModelBackend), jamais les droits temporaires."""
    if not user.is_active or getattr(user, 'is_deleted', False):
        return set()
    return ModelBackend().get_all_permissions(user)


def _require_permanent(actor, permission, message):
    if permission not in permanent_permissions(actor):
        raise RightsError(message)


def _check_owned(actor, permissions):
    missing = sorted({_label(p) for p in permissions} - permanent_permissions(actor))
    if missing:
        raise RightsError(_("Vous ne pouvez accorder que des droits que vous possédez : %(missing)s.")
                          % {'missing': ', '.join(missing)})


def check_user_change(actor, user, *, add_groups=(), add_permissions=(), flags=None):
    """
    Contrôle un changement des droits de `user` par `actor`. `flags` : valeurs voulues des drapeaux.
    Les retraits de groupes ou de permissions n'ont pas de règle propre au-delà des trois premières.
    """
    _require_permanent(actor, MANAGE_USER_PERMISSIONS, _("Vous n'avez pas le droit de gérer les droits des utilisateurs."))
    if actor.pk == user.pk:
        raise RightsError(_("Personne ne peut modifier ses propres droits."))
    current = type(user)._default_manager.get(pk=user.pk) if user.pk else None
    changed = {name: value for name, value in (flags or {}).items()
               if current is None or getattr(current, name) != value}
    if set(changed) & set(SUPERUSER_ONLY_FLAGS) and not _is_active_superuser(actor):
        raise RightsError(_("Seul un superutilisateur peut modifier les statuts superutilisateur et équipe."))
    granted = [_permission(p) for p in add_permissions]
    for group in add_groups:
        granted.extend(group.permissions.select_related('content_type'))
    _check_owned(actor, granted)
    if (current is not None and _is_active_superuser(current)
            and (changed.get('is_superuser') is False or changed.get('is_active') is False)):
        others = type(user)._default_manager.filter(is_superuser=True, is_active=True, is_deleted=False)
        if not others.exclude(pk=current.pk).exists():
            raise RightsError(_("Impossible : c'est le dernier superutilisateur actif."))


def check_account_change(actor, user, *, role, is_active):
    """
    Changement de rôle ou de statut depuis les écrans des comptes. Pendant la transition (P1), le rôle place
    l'utilisateur dans le groupe de ce rôle : un rôle nouveau ou changé est donc une attribution de groupe.
    Rien n'est contrôlé si ni le rôle ni is_active ne changent (modifier l'identité ne touche pas aux droits).
    """
    from django.contrib.auth.models import Group
    from accounts.permissions import ROLE_GROUPS
    current = type(user)._default_manager.get(pk=user.pk) if user.pk else None
    role_changed = current is None or current.role != role
    if not role_changed and current.is_active == is_active:
        return
    add_groups = Group.objects.filter(name=ROLE_GROUPS.get(role)) if role_changed else ()
    check_user_change(actor, current or user, add_groups=add_groups, flags={'is_active': is_active})


def check_group_change(actor, group, *, add_permissions=()):
    """Contrôle un changement des permissions de `group` par `actor`."""
    _require_permanent(actor, MANAGE_GROUPS, _("Vous n'avez pas le droit de gérer les groupes."))
    if group.pk and not _is_active_superuser(actor) and actor.groups.filter(pk=group.pk).exists():
        raise RightsError(_("Personne ne peut modifier un groupe dont il est membre."))
    _check_owned(actor, [_permission(p) for p in add_permissions])


@transaction.atomic
def add_user_to_group(actor, user, group):
    check_user_change(actor, user, add_groups=[group])
    with acting_as(actor):
        user.groups.add(group)


@transaction.atomic
def remove_user_from_group(actor, user, group):
    check_user_change(actor, user)
    with acting_as(actor):
        user.groups.remove(group)


@transaction.atomic
def grant_user_permission(actor, user, permission):
    check_user_change(actor, user, add_permissions=[permission])
    with acting_as(actor):
        user.user_permissions.add(_permission(permission))


@transaction.atomic
def revoke_user_permission(actor, user, permission):
    check_user_change(actor, user)
    with acting_as(actor):
        user.user_permissions.remove(_permission(permission))


@transaction.atomic
def grant_group_permission(actor, group, permission):
    check_group_change(actor, group, add_permissions=[permission])
    with acting_as(actor):
        group.permissions.add(_permission(permission))


@transaction.atomic
def revoke_group_permission(actor, group, permission):
    check_group_change(actor, group)
    with acting_as(actor):
        group.permissions.remove(_permission(permission))


@transaction.atomic
def set_user_flags(actor, user, **flags):
    unknown = set(flags) - set(FLAGS)
    if unknown:
        raise ValueError(f"Drapeaux inconnus : {', '.join(sorted(unknown))}")
    check_user_change(actor, user, flags=flags)
    for name, value in flags.items():
        setattr(user, name, value)
    with acting_as(actor):
        user.save(update_fields=list(flags))



# --- Droits temporaires (D14) ---

@transaction.atomic
def grant_temporary(actor, user, *, group=None, permission=None, starts_at=None, ends_at, reason):
    """Accorde à `user` un groupe OU une permission pour [starts_at, ends_at). Début par défaut : maintenant."""
    from accounts.models import TemporaryGrant
    permission = _permission(permission) if permission is not None else None
    if permission is not None:
        given = {_label(permission)}
    elif group is not None:
        given = {_label(p) for p in group.permissions.select_related('content_type')}
    else:
        given = set()
    if given & NEVER_TEMPORARY:
        raise RightsError(_("La gestion des droits ne s'accorde jamais temporairement."))
    check_user_change(actor, user, add_groups=[group] if group is not None else (),
                      add_permissions=[permission] if permission is not None else ())
    grant = TemporaryGrant(user=user, group=group, permission=permission, starts_at=starts_at or timezone.now(),
                           ends_at=ends_at, reason=(reason or '').strip(), granted_by=actor)
    grant.save()  # contraintes en base : exactement un objet accordé, fin après le début, motif non vide
    with acting_as(actor):
        audit.record_temporary_grant(grant, revoked=False)
    return grant


@transaction.atomic
def revoke_temporary(actor, grant):
    """Révocation anticipée, définitive. Réservée à qui gère les droits, jamais sur ses propres droits."""
    grant = type(grant)._default_manager.select_for_update().get(pk=grant.pk)
    check_user_change(actor, grant.user)
    if grant.revoked_at is not None:
        raise RightsError(_("Ce droit temporaire est déjà révoqué."))
    grant.revoked_at = timezone.now()
    grant.revoked_by = actor
    grant.save(update_fields=['revoked_at', 'revoked_by'])
    with acting_as(actor):
        audit.record_temporary_grant(grant, revoked=True)
    return grant
