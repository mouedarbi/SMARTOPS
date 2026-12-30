"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application des comptes utilisateurs.
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class AccountsConfig(AppConfig):
    """Configuration de l'application accounts."""
    name = 'accounts'
    verbose_name = _("Comptes utilisateurs")  # libellé des écrans de droits, par module

    def ready(self):
        from accounts.signals import connect_signals
        connect_signals()
