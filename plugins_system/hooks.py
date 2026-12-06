"""
Fichier : hooks.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Appel des hooks par le Core. Deux règles valent pour tous les hooks :
              1. seuls les modules actifs du registre (licensing_plugin) répondent : un module
                 désinstallé, encore en mémoire jusqu'au redémarrage, est ignoré ;
              2. un module en erreur est journalisé et ignoré : la page ou l'action du Core continue.
"""

import logging

from .registry import plugin_manager

logger = logging.getLogger(__name__)


def active_module_names():
    """Noms des paquets des modules actifs (python_path du registre)."""
    try:
        from licensing.models import Plugin
        return set(Plugin.objects.filter(is_active=True).values_list('python_path', flat=True))
    except Exception as exc:  # base non migrée, table absente, etc.
        logger.debug("Modules actifs illisibles (%s)", exc)
        return set()


def call_hook(hook_name, **kwargs):
    """
    Appelle `hook_name` sur chaque module actif, un par un, et retourne [(nom du module, résultat)]
    pour les réponses non vides, dans l'ordre d'enregistrement des modules. Un module qui lève une
    exception est journalisé puis ignoré.
    """
    if not hasattr(plugin_manager.hook, hook_name):
        raise ValueError(f"Hook inconnu : {hook_name}")
    active = active_module_names()
    if not active:
        return []
    results = []
    for name, plugin in plugin_manager.list_name_plugin():
        if name not in active:
            continue
        implementation = getattr(plugin, hook_name, None)
        # Seules les méthodes marquées @hookimpl répondent.
        if implementation is None or not hasattr(implementation, 'smartops_impl'):
            continue
        try:
            result = implementation(**kwargs)
        except Exception:
            logger.exception("Module %s : échec du hook %s, module ignoré.", name, hook_name)
            continue
        if result:
            results.append((name, result))
    return results


def collect(hook_name, **kwargs):
    """Réponses en listes de tous les modules actifs, mises bout à bout (ex. : blocs, messages)."""
    items = []
    for _name, result in call_hook(hook_name, **kwargs):
        items.extend(result if isinstance(result, (list, tuple)) else [result])
    return items


def ticket_action_blockers(ticket, action, user=None, **details):
    """Messages des modules qui bloquent `action` sur `ticket` (liste vide : l'action est permise)."""
    return [str(message) for message in collect(
        'validate_ticket_action', ticket=ticket, action=action, user=user, details=details)]


def deletion_blockers(obj, action):
    """Messages des modules qui bloquent l'archivage, la suppression ou la désactivation de `obj`."""
    return [str(message) for message in collect('deletion_blockers', obj=obj, action=action)]
