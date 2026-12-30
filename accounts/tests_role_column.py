"""
Fichier : tests_role_column.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Phase 11 du chantier « Permissions » : colonne `role` supprimée (décision F1 a, migration 0014
              réversible) ; rôle de l'application mobile calculé à partir des groupes (F2) dans le jeton JWT et
              /auth/me/, sans effet des droits temporaires ; plus de rôle dans les écrans ni dans l'admin Django ;
              l'en-tête et « Mon profil » montrent les groupes.
"""

from datetime import timedelta

from django.contrib.auth.models import Group
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser

BEFORE = ('accounts', '0013_administrateur_lecture_droits')
ROLE_MIGRATION = ('accounts', '0014_suppression_role')
FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])


def columns():
    with connection.cursor() as cursor:
        return [c.name for c in connection.introspection.get_table_description(cursor, CustomUser._meta.db_table)]


class RoleColumnMigrationTestCase(TransactionTestCase):
    """Migration 0014 : colonne supprimée à l'aller ; recréée et remplie à partir des groupes au retour."""

    def setUp(self):
        # TransactionTestCase vide les tables entre deux tests : les groupes par défaut créés par les migrations
        # disparaissent. On repart d'avant 0006 pour que les migrations les recréent réellement.
        self.migrate(('accounts', '0005_permissions_metier'))
        self.tearDown()

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def test_column_is_gone(self):
        self.assertNotIn('role', columns())
        self.assertNotIn('role', [field.name for field in CustomUser._meta.get_fields()])

    def test_backward_fills_the_role_from_the_groups(self):
        CustomUser.objects.create_user(username='c_admin', password='x', role='admin')
        CustomUser.objects.create_user(username='c_manager', password='x', role='manager')
        CustomUser.objects.create_user(username='c_tech', password='x', role='technician')
        both = CustomUser.objects.create_user(username='c_both', password='x', role='manager')
        both.groups.add(Group.objects.get(name=perms.GROUP_ADMINISTRATOR))
        CustomUser.objects.create_user(username='c_none', password='x', role=None)
        old_apps = self.migrate(BEFORE)
        self.assertIn('role', columns())
        User = old_apps.get_model('accounts', 'CustomUser')
        self.assertEqual(dict(User.objects.filter(username__startswith='c_').values_list('username', 'role')),
                         {'c_admin': 'admin', 'c_manager': 'manager', 'c_tech': 'technician', 'c_both': 'admin',
                          'c_none': 'technician'})
        self.migrate(ROLE_MIGRATION)
        self.assertNotIn('role', columns())


@override_settings(**FAST)
class MobileRoleTestCase(TestCase):
    """Le rôle fourni à l'application mobile suit les groupes, jamais les droits temporaires (D5, D14, F2)."""

    def setUp(self):
        self.api = APIClient()
        self.user = CustomUser.objects.create_user(username='m_user', password='pass', role='technician')

    def token_role(self):
        response = self.api.post('/api/v1/auth/token/', {'username': 'm_user', 'password': 'pass'})
        return AccessToken(response.data['access'])['role']

    def me_role(self):
        response = self.api.post('/api/v1/auth/token/', {'username': 'm_user', 'password': 'pass'})
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return self.api.get('/api/v1/auth/me/').data['role']

    def test_role_follows_the_groups(self):
        self.assertEqual((self.token_role(), self.me_role()), ('technician', 'technician'))
        self.user.groups.add(Group.objects.get(name=perms.GROUP_MANAGER))
        self.assertEqual((self.token_role(), self.me_role()), ('manager', 'manager'))
        self.user.groups.add(Group.objects.get(name=perms.GROUP_ADMINISTRATOR))
        self.assertEqual((self.token_role(), self.me_role()), ('admin', 'admin'))

    def test_custom_group_only_gives_technician(self):
        self.user.groups.set([Group.objects.create(name='Chef de chantier')])
        self.assertEqual((self.token_role(), self.me_role()), ('technician', 'technician'))

    def test_temporary_group_does_not_change_the_role(self):
        root = CustomUser.objects.create_superuser(username='m_root', email='r@example.com', password='pass')
        rights.grant_temporary(root, self.user, group=Group.objects.get(name=perms.GROUP_MANAGER),
                               ends_at=timezone.now() + timedelta(days=1), reason='Renfort')
        self.assertTrue(CustomUser.objects.get(pk=self.user.pk).has_perm(perms.DASHBOARD_VIEW))
        self.assertEqual((self.token_role(), self.me_role()), ('technician', 'technician'))


@override_settings(**FAST)
class NoRoleOnScreensTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='n_root', email='r@example.com', password='pass')
        self.custom = Group.objects.create(name='Chef de chantier')
        self.target = CustomUser.objects.create_user(username='n_target', password='pass', role=None)
        self.target.groups.add(self.custom)
        self.client.force_login(self.root)

    def test_user_form_and_django_admin_have_no_role_field(self):
        for url in (reverse('user_edit', args=[self.target.pk]), reverse('user_create'),
                    f'/admin/accounts/customuser/{self.target.pk}/change/', '/admin/accounts/customuser/add/'):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'name="role"')

    def test_header_and_profile_show_the_groups(self):
        self.client.force_login(self.target)
        html = self.client.get(reverse('my_profile')).content.decode()
        self.assertIn('Chef de chantier', html.split('id="profile-groups"')[1].split('</div>')[0])
        self.assertIn('@n_target · Chef de chantier', html)
        self.assertNotIn('Technicien', html.split('id="profile-groups"')[1].split('</div>')[0])

    def test_field_worker_box_is_the_only_source_of_the_status(self):
        target = CustomUser.objects.get(pk=self.target.pk)
        target.groups.add(Group.objects.get(name=perms.GROUP_TECHNICIAN))
        target.save()
        self.assertFalse(CustomUser.objects.get(pk=target.pk).is_field_worker)
        target.is_field_worker = True
        target.save()
        target.groups.set([Group.objects.get(name=perms.GROUP_ADMINISTRATOR)])
        target.save()
        self.assertTrue(CustomUser.objects.get(pk=target.pk).is_field_worker)
