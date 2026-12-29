"""
Fichier : tests_groups.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Groupes par défaut (Administrateur, Gestionnaire, Technicien) : matrice des permissions,
              migration de données (création des permissions, rattachement des comptes par rôle,
              réversibilité, idempotence) et synchronisation rôle → groupe pendant la transition (P1).
"""

from importlib import import_module

from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.db.models.signals import post_save
from django.test import TestCase, TransactionTestCase

from accounts import permissions as perms
from accounts.models import CustomUser

MIGRATION = ('accounts', '0006_groupes_par_defaut')
BEFORE = ('accounts', '0005_permissions_metier')


def group_permissions(name):
    """Permissions du groupe `name` ; ensemble vide si le groupe n'existe pas (l'assertion échoue alors proprement)."""
    return {f'{p.content_type.app_label}.{p.codename}'
            for p in Permission.objects.filter(group__name=name).select_related('content_type')}


def default_groups_of(user):
    return set(user.groups.filter(name__in=perms.ROLE_GROUPS.values()).values_list('name', flat=True))


class DefaultGroupsMatrixTestCase(TestCase):
    """Non-régression de la matrice validée (INVENTAIRE.md § 8.2)."""

    def test_default_groups_have_exactly_the_validated_permissions(self):
        for name, expected in perms.DEFAULT_GROUP_PERMISSIONS.items():
            with self.subTest(group=name):
                self.assertEqual(group_permissions(name), set(expected))

    def test_administrator_includes_manager(self):
        self.assertLess(group_permissions(perms.GROUP_MANAGER), group_permissions(perms.GROUP_ADMINISTRATOR))

    def test_ticket_deletion_is_in_no_default_group(self):
        for name in perms.ROLE_GROUPS.values():
            with self.subTest(group=name):
                self.assertNotIn(perms.TICKET_DELETE, group_permissions(name))

    def test_rights_management_only_for_administrator(self):
        for name in (perms.GROUP_MANAGER, perms.GROUP_TECHNICIAN):
            with self.subTest(group=name):
                self.assertFalse({perms.MANAGE_USER_PERMISSIONS, perms.MANAGE_GROUPS} & group_permissions(name))

    def test_technician_portal_only_for_technician(self):
        self.assertIn(perms.TECHNICIAN_PORTAL_ACCESS, group_permissions(perms.GROUP_TECHNICIAN))
        for name in (perms.GROUP_ADMINISTRATOR, perms.GROUP_MANAGER):
            self.assertNotIn(perms.TECHNICIAN_PORTAL_ACCESS, group_permissions(name))

    def test_frozen_matrix_of_the_migration_matches_the_code(self):
        self.assertIn(MIGRATION, MigrationLoader(connection).disk_migrations)
        migration = import_module(f'accounts.migrations.{MIGRATION[1]}')
        self.assertEqual({name: set(values) for name, values in migration.MATRIX.items()},
                         {name: set(values) for name, values in perms.DEFAULT_GROUP_PERMISSIONS.items()})


class DefaultGroupsMigrationTestCase(TransactionTestCase):
    """Migration de données : aller, retour, idempotence, permissions créées par la migration elle-même."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.assertIn(MIGRATION, self.executor.loader.disk_migrations)
        # TransactionTestCase vide les tables entre deux tests sans « dé-appliquer » la migration : on repart de 0005
        # pour que chaque test exécute réellement la migration (sinon les groupes n'existent pas et le test ne prouve rien).
        self.migrate(BEFORE)

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def test_forward_creates_groups_attaches_users_and_creates_missing_permissions(self):
        old_apps = self.migrate(BEFORE)
        self.assertFalse(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).exists())
        User = old_apps.get_model('accounts', 'CustomUser')
        for role in perms.ROLE_GROUPS:
            User.objects.create(username=f'mig_{role}', role=role)
        User.objects.create(username='mig_root', role='admin', is_superuser=True, is_staff=True)
        # Comme sur une base réelle avant le premier post_migrate : les permissions métier n'existent pas encore.
        business = [codename for _app, codename in (p.split('.') for p, _m in perms.BUSINESS_PERMISSIONS)]
        old_apps.get_model('auth', 'Permission').objects.filter(codename__in=business).delete()  # modèle de l'état 0005

        self.migrate(MIGRATION)

        for name, expected in perms.DEFAULT_GROUP_PERMISSIONS.items():
            with self.subTest(group=name):
                self.assertEqual(group_permissions(name), set(expected))
        for role, group in perms.ROLE_GROUPS.items():
            with self.subTest(role=role):
                self.assertEqual(default_groups_of(CustomUser.objects.get(username=f'mig_{role}')), {group})
        self.assertEqual(default_groups_of(CustomUser.objects.get(username='mig_root')), {perms.GROUP_ADMINISTRATOR})

    def test_migration_gives_each_default_group_exactly_the_matrix(self):
        """Après 0006, chaque groupe par défaut a exactement les permissions de la matrice : ni plus, ni moins."""
        self.assertFalse(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).exists())
        self.migrate(MIGRATION)
        self.assertEqual(set(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).values_list('name', flat=True)),
                         set(perms.DEFAULT_GROUP_PERMISSIONS))
        for name, expected in perms.DEFAULT_GROUP_PERMISSIONS.items():
            with self.subTest(group=name):
                actual = group_permissions(name)
                self.assertEqual(sorted(expected - actual), [], 'permissions manquantes')
                self.assertEqual(sorted(actual - expected), [], 'permissions en trop')
                self.assertEqual(Group.objects.get(name=name).permissions.count(), len(expected))

    def test_backward_removes_default_groups(self):
        self.migrate(MIGRATION)
        self.assertEqual(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).count(), 3)
        self.migrate(BEFORE)
        self.assertFalse(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).exists())

    def test_forward_is_idempotent(self):
        state_apps = self.migrate(MIGRATION)  # modèles historiques, comme Django
        user = CustomUser.objects.create_user(username='mig_twice', password='x', role='manager')
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        migration = import_module(f'accounts.migrations.{MIGRATION[1]}')
        migration.create_default_groups(state_apps, None)
        migration.create_default_groups(state_apps, None)
        self.assertEqual(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).count(), 3)
        for name, expected in perms.DEFAULT_GROUP_PERMISSIONS.items():
            self.assertEqual(group_permissions(name), set(expected))
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        self.assertEqual(user.groups.count(), 1)

    def test_rerun_realigns_default_groups_with_role(self):
        state_apps = self.migrate(MIGRATION)  # modèles historiques, comme Django
        user = CustomUser.objects.create_user(username='mig_realign', password='x', role='manager')
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        CustomUser.objects.filter(pk=user.pk).update(role='technician')  # contourne la synchronisation P1
        migration = import_module(f'accounts.migrations.{MIGRATION[1]}')
        migration.create_default_groups(state_apps, None)
        self.assertEqual(default_groups_of(user), {perms.GROUP_TECHNICIAN})


class RoleGroupSyncTestCase(TestCase):
    """P1 : le rôle place l'utilisateur dans le groupe par défaut correspondant, sans toucher à ses autres groupes."""

    def test_creation_puts_user_in_role_group(self):
        for role, group in perms.ROLE_GROUPS.items():
            with self.subTest(role=role):
                user = CustomUser.objects.create_user(username=f'sync_{role}', password='x', role=role)
                self.assertEqual(default_groups_of(user), {group})

    def test_role_change_moves_user_between_default_groups_only(self):
        custom = Group.objects.create(name='Chef de chantier')
        user = CustomUser.objects.create_user(username='sync_move', password='x', role='manager')
        user.groups.add(custom)
        user.role = 'admin'
        user.save()
        self.assertEqual(default_groups_of(user), {perms.GROUP_ADMINISTRATOR})
        self.assertIn(custom, user.groups.all())

    def test_save_without_role_change_keeps_groups_as_they_are(self):
        user = CustomUser.objects.create_user(username='sync_keep', password='x', role='manager')
        user.groups.remove(*Group.objects.filter(name=perms.GROUP_MANAGER))
        user.first_name = 'Nouveau'
        user.save()
        self.assertEqual(default_groups_of(user), set())

    def test_fixture_loading_does_not_touch_groups(self):
        user = CustomUser.objects.create_user(username='sync_raw', password='x', role='manager')
        user.groups.clear()
        user.role = 'admin'
        post_save.send(sender=CustomUser, instance=user, created=False, raw=True)
        self.assertEqual(default_groups_of(user), set())

    def test_permissions_follow_the_role(self):
        user = CustomUser.objects.create_user(username='sync_perms', password='x', role='manager')
        self.assertTrue(CustomUser.objects.get(pk=user.pk).has_perm(perms.DASHBOARD_VIEW))
        user.role = 'technician'
        user.save()
        fresh = CustomUser.objects.get(pk=user.pk)
        self.assertFalse(fresh.has_perm(perms.DASHBOARD_VIEW))
        self.assertTrue(fresh.has_perm(perms.TECHNICIAN_PORTAL_ACCESS))
