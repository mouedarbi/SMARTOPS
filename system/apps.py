"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application système (configuration de l'installation).
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class SystemConfig(AppConfig):
    """Configuration de l'application system."""
    name = 'system'
    verbose_name = _("Système")  # libellé des écrans de droits, par module
