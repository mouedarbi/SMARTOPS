"""
Fichier : signals.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Synchronisation rôle → groupe par défaut pendant la transition du chantier « Permissions » (P1).
              Quand un utilisateur est créé ou que son `role` change, il rejoint le groupe par défaut de ce rôle
              et quitte les deux autres ; ses groupes personnalisés ne sont pas touchés. Retirée en phase 11,
              avec la colonne `role`.
"""

from django.contrib.auth.models import Group
from django.db.models.signals import post_init, post_save

from accounts.models import CustomUser
from accounts.permissions import ROLE_GROUPS


def remember_loaded_role(sender, instance, **kwargs):
    """Retient le rôle tel qu'il était au chargement, pour savoir à l'enregistrement s'il a changé."""
    instance._role_at_load = instance.role


def sync_role_group(sender, instance, created, raw=False, **kwargs):
    if raw:
        return  # chargement de fixtures : les groupes viennent des données elles-mêmes
    if not created and instance.role == instance._role_at_load:
        return
    instance._role_at_load = instance.role
    target_name = ROLE_GROUPS.get(instance.role)
    defaults = Group.objects.filter(name__in=ROLE_GROUPS.values())
    instance.groups.remove(*[group for group in defaults if group.name != target_name])
    target = next((group for group in defaults if group.name == target_name), None)
    if target is not None:
        instance.groups.add(target)


def connect_signals():
    """Appelée par AccountsConfig.ready()."""
    post_init.connect(remember_loaded_role, sender=CustomUser, dispatch_uid='accounts.remember_loaded_role')
    post_save.connect(sync_role_group, sender=CustomUser, dispatch_uid='accounts.sync_role_group')
