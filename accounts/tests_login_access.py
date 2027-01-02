"""
Fichier : tests_login_access.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Un compte sans aucun accès ne peut pas ouvrir de session ; la page 403 permet de se déconnecter.
"""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser, TemporaryGrant
from accounts.tests_rights import permission

NO_ACCESS = "accès à aucun écran"
WRONG = "Identifiant ou mot de passe incorrect."


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LoginAccessTestCase(TestCase):

    def user(self, name, **fields):
        return CustomUser.objects.create_user(username=name, password='pass', **fields)

    def log_in(self, name, password='pass', **headers):
        self.client.logout()
        return self.client.post(reverse('login'), {'username': name, 'password': password}, **headers)

    def assertRefused(self, name):
        response = self.log_in(name)
        self.assertContains(response, NO_ACCESS)
        self.assertNotContains(response, WRONG)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_accounts_without_access_are_refused(self):
        self.user('l_none', role=None)
        self.user('l_tech', role='technician', is_field_worker=False)
        for name in ('l_none', 'l_tech'):
            with self.subTest(name):
                self.assertRefused(name)

    def test_accounts_with_an_access_log_in(self):
        self.user('l_admin', role='admin')
        self.user('l_manager', role='manager')
        self.user('l_field', role='technician', is_field_worker=True)
        self.user('l_staff', role=None, is_staff=True)
        CustomUser.objects.create_superuser(username='l_root', email='r@example.com', password='pass')
        self.user('l_custom', role=None).user_permissions.add(permission(perms.CLIENT_VIEW))
        for name in ('l_admin', 'l_manager', 'l_field', 'l_staff', 'l_root', 'l_custom'):
            with self.subTest(name):
                self.assertEqual(self.log_in(name).status_code, 302)
                self.assertIn('_auth_user_id', self.client.session)

    def test_field_worker_reaches_the_technician_interface(self):
        self.user('l_field', role='technician', is_field_worker=True)
        self.log_in('l_field')
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('technician_dashboard'))

    def test_temporary_right_counts_only_while_it_runs(self):
        user = self.user('l_temp', role=None)
        now = timezone.now()
        grant = TemporaryGrant.objects.create(
            user=user, permission=permission(perms.CLIENT_VIEW), reason='x', granted_by=user,
            starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1))
        self.assertEqual(self.log_in('l_temp').status_code, 302)
        TemporaryGrant.objects.filter(pk=grant.pk).update(ends_at=now - timedelta(minutes=1))
        self.assertRefused('l_temp')

    def test_wrong_password_reveals_nothing(self):
        self.user('l_none', role=None)
        response = self.log_in('l_none', password='faux')
        self.assertContains(response, WRONG)
        self.assertNotContains(response, NO_ACCESS)

    def test_message_is_translated(self):
        self.user('l_none', role=None)
        for language, text in (('nl', 'geen toegang tot een scherm'), ('en', 'no access to any'), ('ar', 'ليس لحسابك')):
            self.assertContains(self.log_in('l_none', HTTP_ACCEPT_LANGUAGE=language), text, msg_prefix=language)

    def test_forbidden_page_lets_the_user_log_out(self):
        self.client.force_login(self.user('l_none', role=None))
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'data-action="logout"', status_code=403)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))
        self.assertNotIn('_auth_user_id', self.client.session)
