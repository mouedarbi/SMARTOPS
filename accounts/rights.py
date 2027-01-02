"""
Fichier : rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.2
Description : Service de gestion des droits (groupes, permissions, drapeaux d'un utilisateur ; permissions d'un
              groupe), avec les règles anti-escalade. Les écrans et l'admin Django passent par
              check_user_change() / check_group_change() ; chaque refus lève RightsError (un PermissionDenied).
              - gérer les droits d'un utilisateur exige manage_user_permissions ; ceux d'un groupe, manage_groups ;
              - seul un superutilisateur modifie is_superuser ou is_staff ;
              - personne ne modifie ses propres droits (ni son compte, ni un groupe dont il est membre, sauf le
                superutilisateur, dont les droits ne dépendent pas de ses groupes) ;
              - on n'accorde que ce qu'on possède en permanent (permissions directes ou de groupe : les droits
                temporaires ne comptent pas) ;
              - un droit réservé au superutilisateur (SUPERUSER_ONLY) ne s'accorde pas, même par un superutilisateur ;
              - on ne change le mot de passe que d'un compte dont on possède tous les droits (password_lock_reason) ;
              - le dernier superutilisateur actif ne perd ni is_superuser ni is_active.
              Les changements sont historisés par accounts.audit, avec l'auteur passé au service.
              Droits temporaires (D14) : grant_temporary / revoke_temporary, mêmes règles, plus : jamais la
              gestion des droits elle-même (permission ou groupe qui la contient), même pour un superutilisateur.
              Écrans (phase 10) : check_account_save / apply_account_rights pour un compte (statuts, groupes,
              permissions individuelles), check_group_save / apply_group_permissions et delete_group pour un
              rôle. Les rôles par défaut ne sont ni renommés ni supprimés (E2) : le rôle de l'application mobile
              est calculé à partir de leur nom (F2).
"""

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _, ngettext

from accounts import audit
from accounts.audit import acting_as
from accounts.backends import NEVER_TEMPORARY
from accounts.permissions import MANAGE_GROUPS, MANAGE_USER_PERMISSIONS, ROLE_GROUPS, SUPERUSER_ONLY

FLAGS = ('is_superuser', 'is_staff', 'is_active')
SUPERUSER_ONLY_FLAGS = ('is_superuser', 'is_staff')
# Rôles par défaut, retrouvés par leur nom (rôle de l'application mobile, F2) : ni renommés ni supprimés.
DEFAULT_GROUP_NAMES = frozenset(ROLE_GROUPS.values())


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


def _check_grantable(permissions):
    """Refuse les permissions réservées au superutilisateur, quel que soit celui qui les accorde."""
    reserved = sorted({_label(p) for p in permissions} & SUPERUSER_ONLY)
    if reserved:
        raise RightsError(_("Droit réservé au superutilisateur : il ne se donne ni à un rôle ni à un utilisateur (%(names)s).")
                          % {'names': ', '.join(reserved)})


def rights_lock_reason(actor, user):
    """
    Raison pour laquelle `actor` ne peut rien changer aux droits de `user` (compte existant), ou None :
    ses propres droits ; ceux d'un superutilisateur, réservés à un superutilisateur actif.
    """
    if not user.pk:
        return None
    if actor.pk == user.pk:
        return _("Personne ne peut modifier ses propres droits.")
    current = type(user)._default_manager.get(pk=user.pk)
    if current.is_superuser and not _is_active_superuser(actor):
        return _("Seul un superutilisateur peut modifier les droits d'un superutilisateur.")
    return None


def password_lock_reason(actor, user):
    """
    Raison pour laquelle `actor` ne peut pas changer le mot de passe de `user`, ou None. Connaître le mot de passe
    d'un compte, c'est pouvoir en exercer les droits : il faut les posséder soi-même (en permanent), et seul un
    superutilisateur actif agit sur un superutilisateur. Son propre mot de passe n'est pas concerné.
    """
    if actor.pk == user.pk or _is_active_superuser(actor):
        return None
    current = type(user)._default_manager.get(pk=user.pk)
    if current.is_superuser:
        return _("Seul un superutilisateur peut changer le mot de passe d'un superutilisateur.")
    # Lus en base, et non par les backends : un compte suspendu peut être réactivé avec ses droits.
    held = Permission.objects.filter(Q(user=current) | Q(group__user=current)).select_related('content_type')
    if ({_label(p) for p in held} | current.get_all_permissions()) - permanent_permissions(actor):
        return _("Vous ne pouvez pas changer le mot de passe d'un utilisateur qui a des droits que vous n'avez pas.")
    return None


def check_user_change(actor, user, *, add_groups=(), add_permissions=(), flags=None):
    """
    Contrôle un changement des droits de `user` par `actor`. `flags` : valeurs voulues des drapeaux.
    Les retraits de groupes ou de permissions n'ont pas de règle propre au-delà des trois premières.
    """
    _require_permanent(actor, MANAGE_USER_PERMISSIONS, _("Vous n'avez pas le droit de gérer les droits des utilisateurs."))
    reason = rights_lock_reason(actor, user)
    if reason:
        raise RightsError(reason)
    current = type(user)._default_manager.get(pk=user.pk) if user.pk else None
    changed = {name: value for name, value in (flags or {}).items()
               if current is None or getattr(current, name) != value}
    if set(changed) & set(SUPERUSER_ONLY_FLAGS) and not _is_active_superuser(actor):
        raise RightsError(_("Seul un superutilisateur peut modifier les statuts superutilisateur et équipe."))
    granted = [_permission(p) for p in add_permissions]
    _check_grantable(granted)
    for group in add_groups:
        granted.extend(group.permissions.select_related('content_type'))
    _check_owned(actor, granted)
    if (current is not None and _is_active_superuser(current)
            and (changed.get('is_superuser') is False or changed.get('is_active') is False)):
        others = type(user)._default_manager.filter(is_superuser=True, is_active=True, is_deleted=False)
        if not others.exclude(pk=current.pk).exists():
            raise RightsError(_("Impossible : c'est le dernier superutilisateur actif."))


def check_account_save(actor, user, *, flags, groups=None, permissions=None):
    """
    Enregistrement d'un compte depuis les écrans. `flags` : valeurs saisies de is_active (et de is_superuser /
    is_staff si l'écran les propose) ; `groups`, `permissions` : groupes et permissions individuelles voulus, ou
    None s'ils ne sont pas saisis (inchangés). Rien n'est contrôlé si aucun droit ne change (modifier l'identité,
    ou créer un compte sans droit, ne touche pas aux droits).
    """
    current = type(user)._default_manager.get(pk=user.pk) if user.pk else None
    if current is None:
        # Création : seuls comptent les statuts qui s'écartent de ceux d'un compte ordinaire.
        flags = {name: value for name, value in flags.items() if value != (name == 'is_active')}
        changed_flags = bool(flags)
    else:
        changed_flags = any(getattr(current, name) != value for name, value in flags.items())
    added_groups = set()
    removed = False
    if groups is not None:
        wanted = set(groups)
        held = set(current.groups.all()) if current is not None else set()
        added_groups |= wanted - held
        removed = bool(held - wanted)
    added_permissions = set()
    if permissions is not None:
        wanted = set(permissions)
        held = set(current.user_permissions.all()) if current is not None else set()
        added_permissions = wanted - held
        removed = removed or bool(held - wanted)
    if not (changed_flags or added_groups or added_permissions or removed):
        return
    check_user_change(actor, current or user, add_groups=added_groups, add_permissions=added_permissions,
                      flags=flags)


def apply_account_rights(actor, user, *, groups=None, permissions=None):
    """Après l'enregistrement contrôlé par check_account_save : groupes et permissions individuelles."""
    with acting_as(actor):
        if groups is not None:
            user.groups.set(groups)
        if permissions is not None:
            user.user_permissions.set(permissions)


def check_group_change(actor, group, *, add_permissions=()):
    """Contrôle un changement des permissions de `group` par `actor`."""
    _require_permanent(actor, MANAGE_GROUPS, _("Vous n'avez pas le droit de gérer les groupes."))
    if group.pk and not _is_active_superuser(actor) and actor.groups.filter(pk=group.pk).exists():
        raise RightsError(_("Personne ne peut modifier un groupe dont il est membre."))
    granted = [_permission(p) for p in add_permissions]
    _check_grantable(granted)
    _check_owned(actor, granted)


def check_group_save(actor, group, permissions):
    """Enregistrement d'un rôle depuis les écrans : `permissions`, l'ensemble voulu."""
    held = set(group.permissions.all()) if group.pk else set()
    check_group_change(actor, group, add_permissions=set(permissions) - held)


def apply_group_permissions(actor, group, permissions):
    with acting_as(actor):
        group.permissions.set(permissions)


def group_deletion_refusal(actor, group):
    """Motif du refus de supprimer `group`, ou None."""
    from accounts.models import TemporaryGrant
    if group.name in DEFAULT_GROUP_NAMES:
        return _("Les rôles par défaut ne peuvent pas être supprimés.")
    try:
        check_group_change(actor, group)
    except RightsError as error:
        return str(error)
    members = group.user_set.filter(is_deleted=False).count()
    if members:
        return ngettext(
            "Ce rôle est attribué à %(count)s utilisateur : retirez-le-lui avant de le supprimer.",
            "Ce rôle est attribué à %(count)s utilisateurs : retirez-le-leur avant de le supprimer.",
            members) % {'count': members}
    if TemporaryGrant.objects.filter(group=group, revoked_at__isnull=True, ends_at__gt=timezone.now()).exists():
        return _("Ce rôle fait l'objet d'un droit temporaire en cours ou à venir : révoquez-le avant de le supprimer.")
    return None


@transaction.atomic
def delete_group(actor, group):
    """Suppression d'un rôle sans membre actif ; ses permissions et ses liens restants sont retirés avec trace."""
    refusal = group_deletion_refusal(actor, group)
    if refusal:
        raise RightsError(refusal)
    with acting_as(actor):
        group.permissions.clear()
        group.user_set.clear()  # comptes supprimés logiquement restés rattachés
        group.delete()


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
