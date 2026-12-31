"""
Fichier : module_rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Droits par défaut d'un module à sa première installation. Un module déclare dans son AppConfig
              `default_role_permissions = {'Gestionnaire': ['view_releve', ...], 'Technicien': [...]}` (codenames du
              module, ou ALL pour toutes ses permissions). Sans déclaration contraire, l'Administrateur reçoit toutes
              les permissions du module, pour pouvoir les distribuer. Appliqué une seule fois par module (signal
              post_migrate, donc pendant l'installation à chaud), tracé dans l'historique (auteur « système »).
              Un module ne donne jamais par défaut une permission d'une autre application.
"""

import logging

from django.conf import settings
from django.contrib.auth.models import Group, Permission

from accounts.permissions import GROUP_ADMINISTRATOR
from accounts.rights import DEFAULT_GROUP_NAMES

logger = logging.getLogger(__name__)

ALL = '__all__'


def is_module(app_config):
    """Vrai pour un module installé depuis le Portail (chargé dynamiquement), jamais pour le core."""
    return app_config.name in getattr(settings, 'DYNAMIC_PLUGIN_APPS', ())


def declared_defaults(app_config):
    """Rôle → permissions du module : toutes à l'Administrateur, complété ou remplacé par la déclaration du module."""
    defaults = {GROUP_ADMINISTRATOR: ALL}
    defaults.update(getattr(app_config, 'default_role_permissions', None) or {})
    return defaults


def apply_module_defaults(app_config, using='default'):
    """Applique les droits par défaut de `app_config`, une seule fois. Retourne True s'ils ont été appliqués."""
    from accounts.models import ModuleRightsInitialization
    label = app_config.label
    if ModuleRightsInitialization.objects.using(using).filter(app_label=label).exists():
        return False
    module_permissions = Permission.objects.using(using).filter(content_type__app_label=label)
    for role, wanted in declared_defaults(app_config).items():
        if role not in DEFAULT_GROUP_NAMES:
            logger.warning("Module %s : rôle par défaut inconnu %r, ignoré.", label, role)
            continue
        group = Group.objects.using(using).filter(name=role).first()
        if group is None:
            continue
        if wanted == ALL:
            given = list(module_permissions)
        else:
            codenames = {code.split('.', 1)[-1] for code in wanted if code.split('.', 1)[0] in (label, code)}
            given = list(module_permissions.filter(codename__in=codenames))
            unknown = codenames - {p.codename for p in given}
            if unknown:
                logger.warning("Module %s : permissions inconnues pour %s, ignorées : %s.", label, role,
                               ', '.join(sorted(unknown)))
        group.permissions.add(*given)
    ModuleRightsInitialization.objects.using(using).create(app_label=label)
    return True


def module_defaults_after_migrate(sender, using='default', **kwargs):
    """post_migrate : après la création des permissions du module par django.contrib.auth."""
    if is_module(sender):
        apply_module_defaults(sender, using=using)
