"""
Fichier : tests_groups.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Groupes par défaut (Administrateur, Gestionnaire, Technicien) : matrice des permissions,
              migration de données 0006 (création des permissions, rattachement des comptes par rôle,
              réversibilité, idempotence), migration 0010 (le groupe Administrateur reçoit l'accès à
              l'interface technicien, pour pouvoir attribuer le rôle technicien sans exception à la règle
              « on n'accorde que ce qu'on possède »), migration 0011 (le Technicien perd view_tickettype),
              migration 0013 (l'Administrateur reçoit la lecture des rôles, de l'historique et des droits
              temporaires, phase 10) et synchronisation rôle → groupe pendant la transition (P1).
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
PORTAL_MIGRATION = ('accounts', '0010_administrateur_portail_technicien')
BEFORE_PORTAL = ('accounts', '0009_droits_temporaires')
TICKET_TYPES_MIGRATION = ('accounts', '0011_technicien_sans_types_intervention')
BEFORE_RIGHTS_READING = ('accounts', '0012_intervenant_terrain')
RIGHTS_READING_MIGRATION = ('accounts', '0013_administrateur_lecture_droits')


def migration_module(key):
    return import_module(f'accounts.migrations.{key[1]}')


def matrix_0006():
    """Matrice figée dans la migration 0006 (état des groupes juste après elle)."""
    return {name: set(values) for name, values in migration_module(MIGRATION).MATRIX.items()}


def matrix_0010():
    """Matrice juste après 0010 : celle de 0006, complétée par ses ajouts."""
    matrix = matrix_0006()
    for name, added in migration_module(PORTAL_MIGRATION).ADDED.items():
        matrix[name] |= set(added)
    return matrix


def matrix_0011():
    """Matrice juste après 0011 : celle de 0010, diminuée de ses retraits."""
    matrix = matrix_0010()
    for name, removed in migration_module(TICKET_TYPES_MIGRATION).REMOVED.items():
        matrix[name] -= set(removed)
    return matrix


def matrix_0013():
    """Matrice juste après 0013 : celle de 0011, complétée par ses ajouts."""
    matrix = matrix_0011()
    for name, added in migration_module(RIGHTS_READING_MIGRATION).ADDED.items():
        matrix[name] |= set(added)
    return matrix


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

    def test_technician_portal_for_technician_and_administrator(self):
        """Le Technicien l'utilise ; l'Administrateur le possède pour pouvoir attribuer le rôle technicien."""
        for name in (perms.GROUP_TECHNICIAN, perms.GROUP_ADMINISTRATOR):
            with self.subTest(group=name):
                self.assertIn(perms.TECHNICIAN_PORTAL_ACCESS, group_permissions(name))
        self.assertNotIn(perms.TECHNICIAN_PORTAL_ACCESS, group_permissions(perms.GROUP_MANAGER))

    def test_administrator_holds_everything_a_role_gives(self):
        """Règle « on n'accorde que ce qu'on possède » : l'Administrateur peut attribuer chacun des trois rôles."""
        administrator = group_permissions(perms.GROUP_ADMINISTRATOR)
        for name in perms.ROLE_GROUPS.values():
            with self.subTest(group=name):
                self.assertEqual(sorted(group_permissions(name) - administrator), [])

    def test_frozen_matrices_of_the_migrations_match_the_code(self):
        """Matrice de 0006, + ajouts de 0010, - retraits de 0011, + ajouts de 0013 = matrice du code."""
        loader = MigrationLoader(connection)
        self.assertIn(MIGRATION, loader.disk_migrations)
        self.assertIn(PORTAL_MIGRATION, loader.disk_migrations)
        self.assertIn(TICKET_TYPES_MIGRATION, loader.disk_migrations)
        self.assertIn(RIGHTS_READING_MIGRATION, loader.disk_migrations)
        self.assertEqual(matrix_0013(),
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

    def migrate_to_latest(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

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

        new_apps = self.migrate(MIGRATION)
        # Modèle historique de l'état 0006 : le vrai modèle a des colonnes ajoutées depuis (is_field_worker, 0012).
        User = new_apps.get_model('accounts', 'CustomUser')

        for name, expected in matrix_0006().items():
            with self.subTest(group=name):
                self.assertEqual(group_permissions(name), expected)
        for role, group in perms.ROLE_GROUPS.items():
            with self.subTest(role=role):
                self.assertEqual(default_groups_of(User.objects.get(username=f'mig_{role}')), {group})
        self.assertEqual(default_groups_of(User.objects.get(username='mig_root')), {perms.GROUP_ADMINISTRATOR})

    def test_migration_gives_each_default_group_exactly_the_matrix(self):
        """Après 0006, chaque groupe par défaut a exactement les permissions de sa matrice : ni plus, ni moins."""
        self.assertFalse(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).exists())
        self.migrate(MIGRATION)
        self.assertEqual(set(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).values_list('name', flat=True)),
                         set(matrix_0006()))
        for name, expected in matrix_0006().items():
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
        self.migrate_to_latest()  # le vrai modèle (création du compte, synchronisation P1) exige le schéma complet
        user = CustomUser.objects.create_user(username='mig_twice', password='x', role='manager')
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        migration = import_module(f'accounts.migrations.{MIGRATION[1]}')
        migration.create_default_groups(state_apps, None)
        migration.create_default_groups(state_apps, None)
        self.assertEqual(Group.objects.filter(name__in=perms.ROLE_GROUPS.values()).count(), 3)
        for name, expected in matrix_0006().items():
            self.assertEqual(group_permissions(name), expected)
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        self.assertEqual(user.groups.count(), 1)

    def test_rerun_realigns_default_groups_with_role(self):
        state_apps = self.migrate(MIGRATION)  # modèles historiques, comme Django
        self.migrate_to_latest()  # le vrai modèle (création du compte, synchronisation P1) exige le schéma complet
        user = CustomUser.objects.create_user(username='mig_realign', password='x', role='manager')
        self.assertEqual(default_groups_of(user), {perms.GROUP_MANAGER})
        CustomUser.objects.filter(pk=user.pk).update(role='technician')  # contourne la synchronisation P1
        migration = import_module(f'accounts.migrations.{MIGRATION[1]}')
        migration.create_default_groups(state_apps, None)
        self.assertEqual(default_groups_of(user), {perms.GROUP_TECHNICIAN})



class AdministratorPortalMigrationTestCase(TransactionTestCase):
    """Migration 0010 : accès à l'interface technicien ajouté au seul groupe Administrateur ; réversible, idempotente."""

    def setUp(self):
        self.assertIn(PORTAL_MIGRATION, MigrationLoader(connection).disk_migrations)
        # Les tables sont vidées entre deux tests sans « dé-appliquer » les migrations : on repart de 0005 pour que
        # 0006 recrée réellement les groupes, puis on s'arrête à 0009 pour que chaque test exécute 0010.
        self.migrate(BEFORE)
        self.migrate(BEFORE_PORTAL)
        self.assertEqual({name: group_permissions(name) for name in perms.ROLE_GROUPS.values()}, matrix_0006())

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def test_forward_gives_administrator_the_portal_and_nothing_else(self):
        self.assertNotIn(perms.TECHNICIAN_PORTAL_ACCESS, group_permissions(perms.GROUP_ADMINISTRATOR))
        self.migrate(PORTAL_MIGRATION)
        for name, expected in matrix_0010().items():
            with self.subTest(group=name):
                actual = group_permissions(name)
                self.assertEqual(sorted(set(expected) - actual), [], 'permissions manquantes')
                self.assertEqual(sorted(actual - set(expected)), [], 'permissions en trop')

    def test_backward_takes_it_back_from_administrator_only(self):
        self.migrate(PORTAL_MIGRATION)
        self.migrate(BEFORE_PORTAL)
        self.assertEqual({name: group_permissions(name) for name in perms.ROLE_GROUPS.values()}, matrix_0006())

    def test_forward_is_idempotent(self):
        state_apps = self.migrate(PORTAL_MIGRATION)
        migration = migration_module(PORTAL_MIGRATION)
        migration.give_portal_to_administrator(state_apps, None)
        migration.give_portal_to_administrator(state_apps, None)
        for name, expected in matrix_0010().items():
            with self.subTest(group=name):
                self.assertEqual(group_permissions(name), set(expected))


class TechnicianTicketTypesMigrationTestCase(TransactionTestCase):
    """Migration 0011 : view_tickettype retirée au seul groupe Technicien ; réversible, idempotente."""

    def setUp(self):
        self.assertIn(TICKET_TYPES_MIGRATION, MigrationLoader(connection).disk_migrations)
        # On repart de 0005 pour que 0006 recrée réellement les groupes, puis on s'arrête à 0010.
        self.migrate(BEFORE)
        self.migrate(PORTAL_MIGRATION)
        self.assertEqual({name: group_permissions(name) for name in perms.ROLE_GROUPS.values()}, matrix_0010())

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def assertMatrix0011(self):
        """État juste après 0011 (la matrice du code y ajoute 0013)."""
        for name, expected in matrix_0011().items():
            with self.subTest(group=name):
                actual = group_permissions(name)
                self.assertEqual(sorted(set(expected) - actual), [], 'permissions manquantes')
                self.assertEqual(sorted(actual - set(expected)), [], 'permissions en trop')

    def test_forward_takes_ticket_types_from_technician_only(self):
        self.assertIn(perms.TICKET_TYPE_VIEW, group_permissions(perms.GROUP_TECHNICIAN))
        self.migrate(TICKET_TYPES_MIGRATION)
        self.assertMatrix0011()
        self.assertIn(perms.TICKET_TYPE_VIEW, group_permissions(perms.GROUP_MANAGER))

    def test_backward_gives_it_back_to_technician(self):
        self.migrate(TICKET_TYPES_MIGRATION)
        self.migrate(PORTAL_MIGRATION)
        self.assertEqual({name: group_permissions(name) for name in perms.ROLE_GROUPS.values()}, matrix_0010())

    def test_forward_is_idempotent(self):
        state_apps = self.migrate(TICKET_TYPES_MIGRATION)
        migration = migration_module(TICKET_TYPES_MIGRATION)
        migration.take_ticket_types_from_technician(state_apps, None)
        migration.take_ticket_types_from_technician(state_apps, None)
        self.assertMatrix0011()


class RightsReadingMigrationTestCase(TransactionTestCase):
    """Migration 0013 : lecture des rôles, de l'historique et des droits temporaires pour l'Administrateur seul."""

    def setUp(self):
        self.assertIn(RIGHTS_READING_MIGRATION, MigrationLoader(connection).disk_migrations)
        # On repart de 0005 pour que 0006 recrée réellement les groupes, puis on s'arrête à 0012.
        self.migrate(BEFORE)
        self.migrate(BEFORE_RIGHTS_READING)
        self.assertEqual(self.matrix(), matrix_0011())

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    @staticmethod
    def matrix():
        return {name: group_permissions(name) for name in perms.ROLE_GROUPS.values()}

    def test_forward_gives_the_reading_to_administrator_only(self):
        self.migrate(RIGHTS_READING_MIGRATION)
        self.assertEqual(self.matrix(), {name: set(values) for name, values in perms.DEFAULT_GROUP_PERMISSIONS.items()})
        for permission in (perms.GROUP_VIEW, perms.PERMISSION_CHANGE_VIEW, perms.TEMPORARY_GRANT_VIEW):
            with self.subTest(permission=permission):
                self.assertIn(permission, group_permissions(perms.GROUP_ADMINISTRATOR))
                self.assertNotIn(permission, group_permissions(perms.GROUP_MANAGER))
                self.assertNotIn(permission, group_permissions(perms.GROUP_TECHNICIAN))

    def test_backward_takes_it_back_from_administrator(self):
        self.migrate(RIGHTS_READING_MIGRATION)
        self.migrate(BEFORE_RIGHTS_READING)
        self.assertEqual(self.matrix(), matrix_0011())

    def test_forward_is_idempotent(self):
        state_apps = self.migrate(RIGHTS_READING_MIGRATION)
        migration = migration_module(RIGHTS_READING_MIGRATION)
        migration.give_rights_reading_to_administrator(state_apps, None)
        migration.give_rights_reading_to_administrator(state_apps, None)
        self.assertEqual(self.matrix(), matrix_0013())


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
