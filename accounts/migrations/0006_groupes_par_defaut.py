"""
Groupes par défaut (chantier « Permissions », phase 1) : Administrateur, Gestionnaire, Technicien.

La matrice est figée ici, comme toute donnée de migration : le test
`accounts.tests_groups.DefaultGroupsMatrixTestCase.test_frozen_matrix_of_the_migration_matches_the_code`
vérifie qu'elle reste identique à `accounts.permissions.DEFAULT_GROUP_PERMISSIONS`.

- Les permissions manquantes (base où `post_migrate` n'a pas encore tourné) sont créées d'abord.
- Chaque compte existant rejoint le groupe de son `role`, et quitte les deux autres groupes par défaut.
- Idempotente (relançable sans doublon) ; le retour arrière supprime les trois groupes.
"""

from django.apps import apps as global_apps
from django.contrib.auth.management import create_permissions
from django.db import DEFAULT_DB_ALIAS, migrations

_MANAGER = (
    'system.view_dashboard', 'system.view_systemconfiguration', 'system.change_systemconfiguration',
    'inventory.view_client', 'inventory.add_client', 'inventory.change_client', 'inventory.delete_client',
    'inventory.view_building', 'inventory.add_building', 'inventory.change_building', 'inventory.delete_building',
    'inventory.view_equipment', 'inventory.add_equipment', 'inventory.change_equipment', 'inventory.delete_equipment',
    'inventory.view_equipmenttype', 'inventory.add_equipmenttype', 'inventory.change_equipmenttype',
    'inventory.delete_equipmenttype', 'inventory.add_equipmenttypefield',
    'maintenance.view_maintenanceticket', 'maintenance.add_maintenanceticket', 'maintenance.change_maintenanceticket',
    'maintenance.assign_ticket', 'maintenance.close_ticket',
    'maintenance.view_technician', 'maintenance.change_technician',
    'maintenance.view_tickettype', 'maintenance.add_tickettype', 'maintenance.change_tickettype',
    'maintenance.delete_tickettype',
    'maintenance.add_interventionphoto', 'maintenance.delete_interventionphoto',
)
_ADMINISTRATOR_ONLY = (
    'accounts.view_customuser', 'accounts.add_customuser', 'accounts.change_customuser',
    'accounts.delete_customuser', 'accounts.manage_user_permissions', 'accounts.manage_groups',
    'system.change_dashboard_layout',
    'licensing.view_plugin', 'licensing.change_plugin', 'licensing.install_module', 'licensing.uninstall_module',
    'licensing.activate_license', 'licensing.sync_portal',
)
MATRIX = {
    'Administrateur': _MANAGER + _ADMINISTRATOR_ONLY,
    'Gestionnaire': _MANAGER,
    'Technicien': ('maintenance.access_technician_portal', 'maintenance.view_tickettype'),
}
ROLE_GROUPS = {'admin': 'Administrateur', 'manager': 'Gestionnaire', 'technician': 'Technicien'}


def create_default_groups(apps, schema_editor):
    using = schema_editor.connection.alias if schema_editor is not None else DEFAULT_DB_ALIAS
    for label in sorted({permission.split('.')[0] for values in MATRIX.values() for permission in values}):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using, apps=apps)

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    User = apps.get_model('accounts', 'CustomUser')

    groups = {}
    for name, permissions in MATRIX.items():
        wanted = []
        for permission in permissions:
            app_label, codename = permission.split('.')
            # .get() : une permission absente ici est une erreur de matrice, la migration doit échouer.
            wanted.append(Permission.objects.using(using).get(content_type__app_label=app_label, codename=codename))
        group, _created = Group.objects.using(using).get_or_create(name=name)
        group.permissions.set(wanted)
        groups[name] = group

    for user in User.objects.using(using).filter(role__in=ROLE_GROUPS):
        target = groups[ROLE_GROUPS[user.role]]
        user.groups.remove(*[group for group in groups.values() if group != target])
        user.groups.add(target)


def remove_default_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.using(schema_editor.connection.alias).filter(name__in=MATRIX).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_permissions_metier'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('inventory', '0010_nom_normalise'),
        ('licensing', '0006_permissions_metier'),
        ('maintenance', '0012_permissions_metier'),
        ('system', '0005_permissions_metier'),
    ]

    operations = [
        migrations.RunPython(create_default_groups, remove_default_groups),
    ]
