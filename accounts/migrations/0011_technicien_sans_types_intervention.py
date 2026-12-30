"""
Le groupe Technicien perd maintenance.view_tickettype (chantier « Permissions », phase 4, décision D12 revue).

Cette permission ouvrait au technicien la page de gestion « Types d'intervention », qui lui est refusée aujourd'hui.
La liste des types de l'API mobile (api/v1/ticket-types/) reste ouverte à tout utilisateur connecté, comme
aujourd'hui. Les retraits sont figés ici (REMOVED) ; le test
`accounts.tests_groups.DefaultGroupsMatrixTestCase.test_frozen_matrices_of_the_migrations_match_the_code` vérifie
que la matrice de 0006, complétée par 0010 puis diminuée de REMOVED, reste identique à
`accounts.permissions.DEFAULT_GROUP_PERMISSIONS`. Idempotente ; le retour arrière rend la permission au groupe.
"""

from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import DEFAULT_DB_ALIAS, migrations

REMOVED = {'Technicien': ('maintenance.view_tickettype',)}


def _permissions(apps, using):
    Permission = apps.get_model('auth', 'Permission')
    for name, labels in REMOVED.items():
        for label in labels:
            app_label, codename = label.split('.')
            yield name, Permission.objects.using(using).filter(
                content_type__app_label=app_label, codename=codename).first()


def take_ticket_types_from_technician(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        if permission is not None:
            for group in Group.objects.using(using).filter(name=name):
                group.permissions.remove(permission)


def give_ticket_types_back_to_technician(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    for label in sorted({label.split('.')[0] for labels in REMOVED.values() for label in labels}):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using, apps=apps)
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        Group.objects.using(using).get_or_create(name=name)[0].permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0010_administrateur_portail_technicien'),
    ]

    operations = [
        migrations.RunPython(take_ticket_types_from_technician, give_ticket_types_back_to_technician),
    ]
