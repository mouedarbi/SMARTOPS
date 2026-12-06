"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application des chantiers (travaux sur plusieurs jours pour un client).
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ChantiersConfig(AppConfig):
    """Configuration de l'application chantiers."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'chantiers'
    verbose_name = _("Chantiers")
