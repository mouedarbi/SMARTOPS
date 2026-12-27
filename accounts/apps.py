"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application des comptes utilisateurs.
"""

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Configuration de l'application accounts."""
    name = 'accounts'

    def ready(self):
        from accounts.signals import connect_signals
        connect_signals()
