"""
Fichier : apps.py
Projet : SMARTOPS (Core Application)
Application : system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'application système (configuration de l'installation).
"""

from django.apps import AppConfig
from django.core.management import call_command
from django.db.models.signals import post_migrate
from django.utils.translation import gettext_lazy as _


def create_cache_table(sender, using, **kwargs):
    """Crée la table du cache (settings.CACHES) avec `migrate` ; sans effet si elle existe déjà."""
    call_command('createcachetable', database=using, verbosity=0)


class SystemConfig(AppConfig):
    """Configuration de l'application system."""
    name = 'system'
    verbose_name = _("Système")  # libellé des écrans de droits, par module

    def ready(self):
        post_migrate.connect(create_cache_table, sender=self, dispatch_uid='system.create_cache_table')
