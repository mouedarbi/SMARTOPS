"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : api
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application de l'API REST.
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ApiConfig(AppConfig):
    """Configuration de l'application api."""
    name = 'api'
    verbose_name = _("API")  # libellé des écrans de droits, par module
