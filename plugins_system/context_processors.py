"""
Fichier : context_processors.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Injecte dynamiquement les menus des plugins dans toutes les pages.
              La base de données (table licensing_plugin) est la source de vérité :
              un module désinstallé disparaît du menu au rafraîchissement suivant,
              sans attendre le redémarrage des workers.
"""

from .hooks import collect


def plugin_menus(request):
    """
    Entrées de menu des modules actifs du registre (licensing_plugin), par le hook register_menu_items.
    Un module désinstallé disparaît au rafraîchissement suivant, même si les workers gunicorn le
    gardent en mémoire jusqu'au redémarrage ; un module en erreur est ignoré (voir hooks.call_hook).
    """
    return {'plugin_menus': collect('register_menu_items')}
