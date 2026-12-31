"""
Fichier : context_processors.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.2
Description : Injecte dynamiquement les menus des plugins dans toutes les pages.
              La base de données (table licensing_plugin) est la source de vérité :
              un module désinstallé disparaît du menu au rafraîchissement suivant,
              sans attendre le redémarrage des workers. Une entrée qui porte la clé `permission` n'est montrée
              qu'à qui a cette permission (ou toutes celles de la liste), décision D13.
"""

from accounts.permissions import has_permissions

from .hooks import collect


def plugin_menus(request):
    """
    Entrées de menu des modules actifs du registre (licensing_plugin), par le hook register_menu_items.
    Un module désinstallé disparaît au rafraîchissement suivant, même si les workers gunicorn le
    gardent en mémoire jusqu'au redémarrage ; un module en erreur est ignoré (voir hooks.call_hook).
    Clé facultative `permission` (« app_label.codename » ou liste) : entrée montrée seulement avec ces permissions,
    compte actif et non supprimé ; sans clé, entrée visible de tous.
    """
    user = getattr(request, 'user', None)
    return {'plugin_menus': [item for item in collect('register_menu_items') if visible_to(item, user)]}


def visible_to(item, user):
    """
    Élément d'un module (entrée de menu, droplet, bloc de fiche) : visible sans clé `permission` ; sinon seulement
    avec cette permission, ou toutes celles de la liste (compte actif et non supprimé).
    """
    required = item.get('permission')
    if not required:
        return True
    required = (required,) if isinstance(required, str) else tuple(required)
    return user is not None and has_permissions(user, required)  # visiteur anonyme : aucune permission
