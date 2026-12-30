"""
Le groupe Administrateur reçoit la lecture des rôles, de l'historique des droits et des droits temporaires
(chantier « Permissions », phase 10, décision E3).

Les écrans de la phase 10 exigent la lecture de ce qu'ils listent : liste des rôles (auth.view_group), historique
de la fiche utilisateur (accounts.view_permissionchange), droits temporaires (accounts.view_temporarygrant).
L'Administrateur garde ainsi l'accès qu'il a aujourd'hui à la gestion des droits. Les ajouts sont figés ici
(ADDED) ; le test `accounts.tests_groups.DefaultGroupsMatrixTestCase.test_frozen_matrices_of_the_migrations_match_the_code`
vérifie que la matrice des migrations reste identique à `accounts.permissions.DEFAULT_GROUP_PERMISSIONS`.
Idempotente ; le retour arrière retire ces permissions du seul groupe Administrateur.
"""

from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import DEFAULT_DB_ALIAS, migrations

ADDED = {'Administrateur': ('auth.view_group', 'accounts.view_permissionchange', 'accounts.view_temporarygrant')}


def _permissions(apps, using):
    Permission = apps.get_model('auth', 'Permission')
    for name, labels in ADDED.items():
        for label in labels:
            app_label, codename = label.split('.')
            yield name, Permission.objects.using(using).get(content_type__app_label=app_label, codename=codename)


def give_rights_reading_to_administrator(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    for label in sorted({label.split('.')[0] for labels in ADDED.values() for label in labels}):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using, apps=apps)
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        Group.objects.using(using).get_or_create(name=name)[0].permissions.add(permission)


def take_rights_reading_from_administrator(apps, schema_editor):
    using = schema_editor.connection.alias
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        for group in Group.objects.using(using).filter(name=name):
            group.permissions.remove(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0012_intervenant_terrain'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(give_rights_reading_to_administrator, take_rights_reading_from_administrator),
    ]
