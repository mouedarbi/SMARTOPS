"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application de maintenance (tickets et interventions).
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MaintenanceConfig(AppConfig):
    """Configuration de l'application maintenance."""
    name = 'maintenance'
    verbose_name = _("Maintenance")  # libellé des écrans de droits, par module

    def ready(self):
        from . import module_events  # noqa: F401  (événements des tickets pour les modules)
