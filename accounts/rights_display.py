"""
Fichier : rights_display.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Présentation des droits pour les écrans de la phase 10 (plan § 4.8, § 4.9) : permissions regroupées
              par module (verbose_name de l'AppConfig, modules chargés dynamiquement compris), libellés français des
              permissions automatiques, droits effectifs d'un utilisateur avec leur origine (individuel, groupe,
              droit temporaire en cours). Aucune règle d'accès ici : celles-ci restent dans accounts.permissions,
              accounts.rights et accounts.backends.
"""

from collections import defaultdict

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from accounts import permissions as perms
from accounts.backends import NEVER_TEMPORARY
from accounts.rights import permanent_permissions

# Libellés des permissions créées automatiquement par Django pour chaque modèle.
ACTIONS = {'view': _("Consulter"), 'add': _("Ajouter"), 'change': _("Modifier"), 'delete': _("Supprimer")}

# Composants techniques : leurs permissions n'ouvrent aucun écran de SMARTOPS, elles ne sont pas proposées.
TECHNICAL_APPS = frozenset({'admin', 'contenttypes', 'sessions', 'token_blacklist', 'axes', 'auditlog', 'schedule',
                            'notifications'})

SOURCE_INDIVIDUAL = 'individual'
SOURCE_GROUP = 'group'
SOURCE_TEMPORARY = 'temporary'


def permission_code(permission):
    return f'{permission.content_type.app_label}.{permission.codename}'


def module_label(app_label):
    """Nom du module : verbose_name de l'application, sinon son étiquette (application désinstallée)."""
    try:
        return str(apps.get_app_config(app_label).verbose_name)
    except LookupError:
        return app_label


def permission_label(permission):
    """« Consulter : client » pour une permission automatique ; sinon le nom déclaré de la permission."""
    action, _sep, model_name = permission.codename.partition('_')
    model = permission.content_type.model_class()
    if action in ACTIONS and model is not None and model_name == model._meta.model_name:
        return f'{ACTIONS[action]} : {model._meta.verbose_name}'
    return permission.name


def is_loaded(app_label):
    """Vrai si l'application est chargée ; faux pour un module désactivé ou désinstallé (permissions conservées)."""
    try:
        apps.get_app_config(app_label)
    except LookupError:
        return False
    return True


def offered():
    """
    Filtre des permissions proposées. Core : celles que les écrans ou l'API utilisent (accounts.permissions), pas
    les autres que Django crée pour chaque modèle. Module chargé : toutes les siennes.
    """
    core = {}
    for code in set(perms.all_permissions()) - perms.DJANGO_ADMIN_ONLY:
        app_label, codename = code.split('.')
        core.setdefault(app_label, set()).add(codename)
    modules = {config.label for config in apps.get_app_configs()} - TECHNICAL_APPS - set(core)
    condition = Q(content_type__app_label__in=modules)
    for app_label, codenames in core.items():
        condition |= Q(content_type__app_label=app_label, codename__in=codenames)
    return condition


def all_permissions():
    """Permissions proposées dans les écrans : ni module non chargé, ni composant ou droit technique."""
    return Permission.objects.select_related('content_type').filter(offered())


def hidden_permission_ids(permissions):
    """Identifiants des permissions de `permissions` (QuerySet) non proposées : à conserver à l'enregistrement."""
    return list(permissions.exclude(offered()).values_list('pk', flat=True))


def by_module(items):
    """
    [(Permission, données)] → [{'app_label', 'label', 'permissions': [{'permission', 'code', 'label', ...}]}],
    modules et permissions triés par libellé.
    """
    modules = defaultdict(list)
    for permission, data in items:
        if not is_loaded(permission.content_type.app_label):
            continue  # module désactivé ou désinstallé : ses droits ne s'affichent pas
        modules[permission.content_type.app_label].append(
            {'permission': permission, 'code': permission_code(permission), 'label': permission_label(permission),
             **data})
    result = [{'app_label': app_label, 'label': module_label(app_label),
               'permissions': sorted(rows, key=lambda row: (str(row['label']).lower(), row['code']))}
              for app_label, rows in modules.items()]
    return sorted(result, key=lambda module: (module['label'].lower(), module['app_label']))


def grant_lock(permission, owned):
    """Raison pour laquelle on ne peut pas accorder `permission` quand on possède `owned`, ou None (accounts.rights)."""
    code = permission_code(permission)
    if code in perms.SUPERUSER_ONLY:
        return _("réservé au superutilisateur")
    if code not in owned:
        return _("vous ne possédez pas ce droit")
    return None


def permission_grid(selected_ids, actor, held_ids=(), inherited=None, groups=None):
    """
    Grille de saisie : permissions proposées, cochées si sélectionnées. Celles que `actor` ne peut pas accorder sont
    verrouillées, sauf si elles sont déjà détenues (`held_ids`) : on peut toujours les retirer. `inherited` : groupes
    qui les donnent déjà ; `groups` : identifiants de tous les groupes qui les donnent, pour suivre les cases cochées.
    """
    inherited, groups = inherited or {}, groups or {}
    owned = permanent_permissions(actor)

    def row(permission):
        locked = None if permission.pk in held_ids else grant_lock(permission, owned)
        return {'checked': permission.pk in selected_ids and not locked, 'locked': locked,
                'inherited': inherited.get(permission.pk, []), 'groups': groups.get(permission.pk, [])}
    return by_module((permission, row(permission)) for permission in all_permissions())


def groups_by_permission():
    """{id de permission: [id des groupes qui la donnent]}."""
    result = defaultdict(list)
    for group_id, permission_id in Group.permissions.through.objects.values_list('group_id', 'permission_id'):
        result[permission_id].append(group_id)
    return result


def group_inherited(user):
    """{id de permission: [noms des groupes de `user` qui la donnent]}."""
    inherited = defaultdict(list)
    if user.pk:
        for group in user.groups.order_by('name').prefetch_related('permissions'):
            for permission in group.permissions.all():
                inherited[permission.pk].append(group.name)
    return inherited


def active_grants(user):
    from accounts.models import TemporaryGrant
    now = timezone.now()
    return (TemporaryGrant.objects.filter(user=user, starts_at__lte=now, ends_at__gt=now, revoked_at__isnull=True)
            .select_related('group', 'permission__content_type'))


def effective_rights(user):
    """
    Droits effectifs de `user` par module, chacun avec ses origines : {'kind': individual | group | temporary,
    'name': groupe ou None, 'ends_at': fin du droit temporaire}. Même calcul que les backends : rien pour un compte
    inactif ou supprimé, jamais la gestion des droits par un droit temporaire. Le superutilisateur a tous les
    droits sans qu'ils soient listés (l'écran l'indique).
    """
    if not user.is_active or user.is_deleted:
        return []
    sources = defaultdict(list)
    for permission in user.user_permissions.select_related('content_type'):
        sources[permission].append({'kind': SOURCE_INDIVIDUAL, 'name': None, 'ends_at': None})
    for group in user.groups.order_by('name').prefetch_related('permissions__content_type'):
        for permission in group.permissions.all():
            sources[permission].append({'kind': SOURCE_GROUP, 'name': group.name, 'ends_at': None})
    for grant in active_grants(user):
        granted = [grant.permission] if grant.permission_id else grant.group.permissions.select_related('content_type')
        for permission in granted:
            if permission_code(permission) not in NEVER_TEMPORARY:
                sources[permission].append({'kind': SOURCE_TEMPORARY, 'name': grant.group.name if grant.group_id else None,
                                            'ends_at': grant.ends_at})
    return by_module((permission, {'sources': found}) for permission, found in sources.items())
