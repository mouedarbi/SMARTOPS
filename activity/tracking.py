"""
Fichier : tracking.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Données suivies par le journal : modèles du core et des modules, champs exclus ou masqués.
"""

import re

from auditlog.registry import auditlog
from django.apps import apps
from django.conf import settings

# Modèles du core suivis : {modèle: champs exclus (techniques, calculés, position GPS)}. Les droits et les statuts
# d'un rôle ou d'un compte passent par accounts.audit ; le mot de passe par activity.signals.
CORE_MODELS = {
    'accounts.CustomUser': ('password', 'last_login', 'deleted_at'),
    'auth.Group': (),
    'system.SystemConfiguration': ('installation_uuid', 'installation_secret', 'last_sync_portal'),
    'licensing.Plugin': (),
    'inventory.Client': ('name_key', 'status_changed_at'),
    'inventory.Building': (),
    'inventory.EquipmentType': (),
    'inventory.EquipmentTypeField': (),
    'inventory.Equipment': (),
    'maintenance.Technician': (),
    'maintenance.TicketType': (),
    'maintenance.MaintenanceTicket': ('event', 'start_latitude', 'start_longitude'),
    'maintenance.InterventionPhoto': (),
    'maintenance.TeamMember': (),
    'maintenance.WorkPeriod': ('start_latitude', 'start_longitude'),
    'maintenance.TicketComment': (),
}

# Champs dont le changement est noté sans jamais montrer la valeur, dans le core comme dans les modules.
SENSITIVE_NAME = re.compile(r'password|passwd|secret|token|credential|(^|_)(api|private|license|access)_?key|^key$|(^|_)(pin|iban)($|_)', re.I)
MASK = '••••••'


def mask(value):
    """Valeur masquée d'un champ sensible ; un champ vide reste vide (on voit ainsi un ajout ou un retrait)."""
    return value if value in ('', 'None') else MASK


def tracked_fields(model, excluded=()):
    """Colonnes suivies : ni clé primaire, ni date automatique, ni champ exclu. Les relations inverses non plus."""
    return [field.name for field in model._meta.concrete_fields
            if not field.primary_key and field.name not in excluded
            and not getattr(field, 'auto_now', False) and not getattr(field, 'auto_now_add', False)]


def track(model, excluded=()):
    """Suit les créations, modifications et suppressions de `model`."""
    fields = tracked_fields(model, excluded)
    if auditlog.contains(model) or not fields:
        return
    auditlog.register(model, include_fields=fields, mask_fields=[name for name in fields if SENSITIVE_NAME.search(name)],
                      mask_callable='activity.tracking.mask')


def track_core():
    for label, excluded in CORE_MODELS.items():
        track(apps.get_model(label), excluded)


def track_app(config):
    """
    Suit tous les modèles d'un module. Son AppConfig peut en écarter : `activity_excluded_models = ('Mesure',)`
    (données techniques ou très fréquentes).
    """
    excluded = {name.lower() for name in getattr(config, 'activity_excluded_models', ())}
    for model in config.get_models():
        if model._meta.managed and not model._meta.proxy and model._meta.model_name not in excluded:
            track(model)


def track_modules():
    """Modules actifs, chargés au démarrage (settings.DYNAMIC_PLUGIN_APPS : paquet ou chemin de son AppConfig)."""
    paths = tuple(getattr(settings, 'DYNAMIC_PLUGIN_APPS', ()))
    for config in apps.get_app_configs():
        if any(path == config.name or path.startswith(f'{config.name}.apps.') for path in paths):
            track_app(config)
