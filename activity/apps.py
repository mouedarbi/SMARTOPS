"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Journal d'activité : qui a créé, modifié ou supprimé quoi, droits, mots de passe et connexions.
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ActivityConfig(AppConfig):
    """Configuration de l'application activity."""
    name = 'activity'
    verbose_name = _("Journal d'activité")  # libellé des écrans de droits, par module

    def ready(self):
        from activity import signals, tracking
        tracking.track_core()
        tracking.track_modules()
        signals.connect_signals()
