"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : licensing
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application des licences et des modules premium.
"""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class LicensingConfig(AppConfig):
    """Configuration de l'application licensing."""
    name = 'licensing'
    verbose_name = _("Modules et licences")  # libellé des écrans de droits, par module
