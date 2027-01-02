"""
Fichier : audit.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Historique des changements de droits (D6) et auteur du changement (P4).
              L'auteur est porté par une ContextVar : posée par CurrentActorMiddleware pendant une requête,
              ou par acting_as() (service accounts.rights). Hors requête (shell, commandes, migrations),
              l'auteur est « système ». Les signaux m2m_changed et post_save écrivent une ligne
              PermissionChange par élément ajouté, retiré ou modifié, quel que soit le chemin (vue, admin,
              shell). Ils sont branchés sur les vrais modèles : une migration, qui travaille sur des modèles
              historiques, n'écrit donc pas d'historique. La synchronisation rôle → groupe (P1) s'exécute
              dans history_suppressed().
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth.models import Group, Permission
from django.db.models.signals import m2m_changed
from django.utils import timezone

# Utilisateur à l'origine des changements en cours (None : « système »).
ACTOR = ContextVar('accounts_actor', default=None)
# Vrai pendant les écritures qui ne doivent pas laisser de trace (synchronisation P1).
SUPPRESSED = ContextVar('accounts_history_suppressed', default=False)
SYSTEM_LABEL = 'système'

# Drapeaux suivis, avec leur valeur par défaut (référence à la création d'un compte).
TRACKED_FLAGS = {'is_superuser': False, 'is_staff': False, 'is_active': True}


class RequestActor:
    """
    Auteur d'une requête, lu au moment du changement : l'API n'identifie l'utilisateur (jeton JWT) qu'après les
    middlewares, et le pose alors sur la requête.
    """

    def __init__(self, request):
        self.request = request


def current_actor():
    """Auteur des changements en cours : un utilisateur connecté, ou None (« système »)."""
    user = ACTOR.get()
    if isinstance(user, RequestActor):
        user = getattr(user.request, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', False):
        return None
    return user


@contextmanager
def acting_as(user):
    """Attribue à `user` les changements faits dans le bloc."""
    token = ACTOR.set(user)
    try:
        yield
    finally:
        ACTOR.reset(token)


@contextmanager
def history_suppressed():
    """Les changements faits dans le bloc ne sont pas historisés (synchronisation P1)."""
    token = SUPPRESSED.set(True)
    try:
        yield
    finally:
        SUPPRESSED.reset(token)


def _permission_label(permission):
    return f'{permission.content_type.app_label}.{permission.codename}'


def _write(rows):
    if SUPPRESSED.get() or not rows:
        return
    from accounts.models import PermissionChange
    actor = current_actor()
    label = actor.get_username() if actor is not None else SYSTEM_LABEL
    PermissionChange.objects.bulk_create([
        PermissionChange(actor=actor, actor_label=label, **row) for row in rows
    ])
    from activity.recorder import record_rights
    record_rights(rows)


# --- Relations plusieurs-à-plusieurs : groupes d'un utilisateur, permissions d'un utilisateur ou d'un groupe ---

def _m2m_specs():
    """Table de liaison → (modèle « propriétaire », nom du champ, type d'historique)."""
    from accounts.models import CustomUser, PermissionChange
    return {
        CustomUser.groups.through: (CustomUser, 'groups', PermissionChange.USER_GROUP),
        CustomUser.user_permissions.through: (CustomUser, 'user_permissions', PermissionChange.USER_PERMISSION),
        Group.permissions.through: (Group, 'permissions', PermissionChange.GROUP_PERMISSION),
    }


def _linked_pairs(through, owner_model, field_name, instance, reverse, pk_set=None):
    """Couples (id propriétaire, id lié) présents en base pour `instance`, limités à `pk_set` s'il est donné."""
    field = owner_model._meta.get_field(field_name)
    owner_column, related_column = f'{field.m2m_field_name()}_id', f'{field.m2m_reverse_field_name()}_id'
    mine, other = (related_column, owner_column) if reverse else (owner_column, related_column)
    links = through.objects.filter(**{mine: instance.pk})
    if pk_set is not None:
        links = links.filter(**{f'{other}__in': pk_set})
    return list(links.values_list(owner_column, related_column))


def _rows(owner_model, kind, pairs, action):
    from accounts.models import PermissionChange
    if not pairs:
        return []
    related_model = Group if kind == PermissionChange.USER_GROUP else Permission
    owners = owner_model._default_manager.in_bulk({owner for owner, _related in pairs})
    related_qs = related_model._default_manager.all()
    if related_model is Permission:
        related_qs = related_qs.select_related('content_type')
    related = related_qs.in_bulk({item for _owner, item in pairs})
    rows = []
    for owner_id, related_id in pairs:
        owner, item = owners[owner_id], related[related_id]
        if kind == PermissionChange.GROUP_PERMISSION:
            row = {'group': owner, 'target_label': owner.name, 'value': _permission_label(item)}
        elif kind == PermissionChange.USER_GROUP:
            row = {'user': owner, 'group': item, 'target_label': owner.get_username(), 'value': item.name}
        else:
            row = {'user': owner, 'target_label': owner.get_username(), 'value': _permission_label(item)}
        rows.append({'kind': kind, 'action': action, **row})
    return rows


def record_m2m_change(sender, instance, action, reverse, model, pk_set, **kwargs):
    from accounts.models import PermissionChange
    spec = _m2m_specs().get(sender)
    if spec is None or SUPPRESSED.get():
        return
    owner_model, field_name, kind = spec
    pending = instance.__dict__.setdefault('_audit_pending', {})
    if action in ('pre_remove', 'pre_clear'):
        # Ce qui est réellement lié avant le retrait (un retrait d'élément absent ne laisse pas de trace).
        pending[(sender, action[4:])] = _linked_pairs(sender, owner_model, field_name, instance, reverse,
                                                     pk_set if action == 'pre_remove' else None)
        return
    if action == 'post_add':
        pairs = [(instance.pk, pk) for pk in pk_set] if not reverse else [(pk, instance.pk) for pk in pk_set]
        _write(_rows(owner_model, kind, pairs, PermissionChange.ADDED))
    elif action in ('post_remove', 'post_clear'):
        _write(_rows(owner_model, kind, pending.pop((sender, action[5:]), []), PermissionChange.REMOVED))


# --- Drapeaux is_superuser / is_staff / is_active ---

def remember_loaded_flags(instance):
    """Valeurs des drapeaux au chargement (seulement celles déjà chargées : pas de requête ici)."""
    instance._flags_at_load = {name: instance.__dict__[name] for name in TRACKED_FLAGS if name in instance.__dict__}


def record_flag_changes(instance, created):
    from accounts.models import PermissionChange
    before = TRACKED_FLAGS if created else getattr(instance, '_flags_at_load', {})
    rows = []
    for name in TRACKED_FLAGS:
        if name not in before or name not in instance.__dict__:
            continue
        old, new = before[name], instance.__dict__[name]
        if old != new:
            rows.append({'kind': PermissionChange.USER_FLAG, 'action': PermissionChange.CHANGED, 'user': instance,
                         'target_label': instance.get_username(), 'value': name, 'old_value': old, 'new_value': new})
    _write(rows)
    remember_loaded_flags(instance)


# --- Droits temporaires (D14) : une ligne à l'attribution, une à la révocation (l'échéance se déduit de ends_at) ---

def record_temporary_grant(grant, revoked):
    from accounts.models import PermissionChange
    start = timezone.localtime(grant.starts_at).strftime('%d/%m/%Y %H:%M')
    end = timezone.localtime(grant.ends_at).strftime('%d/%m/%Y %H:%M')
    _write([{
        'kind': PermissionChange.TEMPORARY_GRANT,
        'action': PermissionChange.REMOVED if revoked else PermissionChange.ADDED,
        'user': grant.user, 'group': grant.group, 'target_label': grant.user.get_username(),
        'value': f'{grant.granted_label} du {start} au {end}',
    }])

def connect_history_signals():
    for through in _m2m_specs():
        m2m_changed.connect(record_m2m_change, sender=through, dispatch_uid=f'accounts.audit.{through._meta.label}')
