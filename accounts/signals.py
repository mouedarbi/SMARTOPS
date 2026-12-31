"""
Fichier : signals.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Branche l'historique des changements de droits (accounts.audit) : valeurs des statuts au
              chargement d'un compte, statuts modifiés à l'enregistrement, groupes et permissions. La
              synchronisation rôle → groupe de la transition (P1) a été retirée en phase 11 avec la colonne `role`.
"""

from django.db.models.signals import post_init, post_save

from accounts import audit
from accounts.models import CustomUser


def remember_loaded_flags(sender, instance, **kwargs):
    """Retient les statuts tels qu'ils étaient au chargement, pour savoir à l'enregistrement s'ils ont changé."""
    audit.remember_loaded_flags(instance)


def record_flag_changes(sender, instance, created, **kwargs):
    audit.record_flag_changes(instance, created)


def connect_signals():
    """Appelée par AccountsConfig.ready()."""
    post_init.connect(remember_loaded_flags, sender=CustomUser, dispatch_uid='accounts.remember_loaded_flags')
    post_save.connect(record_flag_changes, sender=CustomUser, dispatch_uid='accounts.record_flag_changes')
    audit.connect_history_signals()
    # Droits par défaut d'un module, à sa première installation (après la création de ses permissions).
    from django.db.models.signals import post_migrate
    from accounts.module_rights import module_defaults_after_migrate
    post_migrate.connect(module_defaults_after_migrate, dispatch_uid='accounts.module_default_rights')
