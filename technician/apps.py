"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : technician
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application web mobile des techniciens.
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class TechnicianConfig(AppConfig):
    """Configuration de l'application technician."""
    name = 'technician'
    verbose_name = _("Interface terrain")  # libellé des écrans de droits, par module
