"""
Le groupe Administrateur reçoit maintenance.access_technician_portal (chantier « Permissions », phase 2).

Il attribue le rôle technicien (groupe Technicien) ; la règle anti-escalade « on n'accorde que ce qu'on possède »
s'applique sans exception : il doit donc posséder cette permission. Les ajouts sont figés ici (ADDED) ; le test
`accounts.tests_groups.DefaultGroupsMatrixTestCase.test_frozen_matrices_of_the_migrations_match_the_code` vérifie
que la matrice de 0006 complétée par ADDED reste identique à `accounts.permissions.DEFAULT_GROUP_PERMISSIONS`.
Idempotente ; le retour arrière retire la permission du seul groupe Administrateur.
"""

from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import DEFAULT_DB_ALIAS, migrations

ADDED = {'Administrateur': ('maintenance.access_technician_portal',)}


def _permissions(apps, using):
    Permission = apps.get_model('auth', 'Permission')
    for name, labels in ADDED.items():
        for label in labels:
            app_label, codename = label.split('.')
            yield name, Permission.objects.using(using).get(content_type__app_label=app_label, codename=codename)


def give_portal_to_administrator(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    for label in sorted({label.split('.')[0] for labels in ADDED.values() for label in labels}):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using, apps=apps)
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        Group.objects.using(using).get_or_create(name=name)[0].permissions.add(permission)


def take_portal_from_administrator(apps, schema_editor):
    using = schema_editor.connection.alias
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        for group in Group.objects.using(using).filter(name=name):
            group.permissions.remove(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0009_droits_temporaires'),
        ('maintenance', '0012_permissions_metier'),
    ]

    operations = [
        migrations.RunPython(give_portal_to_administrator, take_portal_from_administrator),
    ]
