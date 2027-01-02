"""
Le groupe Administrateur reçoit la consultation du journal d'activité (activity.view_activityentry).

Ajout figé ici (ADDED), vérifié par accounts.tests_groups. Idempotente ; le retour arrière retire cette permission
du seul groupe Administrateur.
"""

from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import DEFAULT_DB_ALIAS, migrations

ADDED = {'Administrateur': ('activity.view_activityentry',)}


def _permissions(apps, using):
    Permission = apps.get_model('auth', 'Permission')
    for name, labels in ADDED.items():
        for label in labels:
            app_label, codename = label.split('.')
            yield name, Permission.objects.using(using).get(content_type__app_label=app_label, codename=codename)


def give_activity_log_to_administrator(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    for label in sorted({label.split('.')[0] for labels in ADDED.values() for label in labels}):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using, apps=apps)
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        Group.objects.using(using).get_or_create(name=name)[0].permissions.add(permission)


def take_activity_log_from_administrator(apps, schema_editor):
    using = schema_editor.connection.alias
    Group = apps.get_model('auth', 'Group')
    for name, permission in _permissions(apps, using):
        for group in Group.objects.using(using).filter(name=name):
            group.permissions.remove(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0016_langue_arabe'),
        ('activity', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(give_activity_log_to_administrator, take_activity_log_from_administrator),
    ]
