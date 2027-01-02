"""
Fichier : tests_user_password.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Mot de passe d'un utilisateur : en tête du formulaire de création, avec confirmation ; changement depuis
              la fiche ; on n'agit que sur un compte dont on possède tous les droits, administration Django comprise.
"""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser
from accounts.tests_rights import admin_form_data, fresh, permission
from accounts.tests_screens import account_data

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
NEW = 'Une-phrase-de-passe-42'


@override_settings(**FAST)
class UserPasswordTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='pw_root', email='r@example.com', password='pass')
        self.other_root = CustomUser.objects.create_superuser(username='pw_other', email='o@example.com',
                                                              password='pass')
        self.admin = CustomUser.objects.create_user(username='pw_admin', password='pass', role='admin', is_staff=True)
        self.target = CustomUser.objects.create_user(username='pw_target', password='pass', role='technician')

    def change(self, actor, user, second=NEW):
        self.client.force_login(actor)
        return self.client.post(reverse('user_password', args=[user.pk]),
                                {'new_password1': NEW, 'new_password2': second})

    def admin_change(self, actor, user):
        self.client.force_login(actor)
        return self.client.post(f'/admin/accounts/customuser/{user.pk}/password/',
                                {'password1': NEW, 'password2': NEW, 'usable_password': 'true',
                                 'set-password': '1'})

    # --- Création ----------------------------------------------------------------------------------------------

    def test_password_comes_right_after_the_username(self):
        self.client.force_login(self.root)
        html = self.client.get(reverse('user_create')).content.decode()
        names = ('username', 'password', 'password_confirm', 'first_name', 'is_active', 'groups', 'user_permissions')
        positions = [html.index(f'name="{name}"') for name in names]
        self.assertEqual(positions, sorted(positions))

    def test_creation_needs_the_same_password_twice(self):
        self.client.force_login(self.root)
        data = {'username': 'pw_new', 'email': 'n@example.com', 'language': 'fr', 'is_active': 'on', 'password': NEW}
        for confirmation in ('', 'autre'):
            response = self.client.post(reverse('user_create'), {**data, 'password_confirm': confirmation})
            self.assertEqual(response.status_code, 200)
            self.assertIn('password_confirm', response.context['form'].errors)
        self.assertFalse(CustomUser.objects.filter(username='pw_new').exists())
        self.assertEqual(self.client.post(reverse('user_create'), {**data, 'password_confirm': NEW}).status_code, 302)
        self.assertTrue(CustomUser.objects.get(username='pw_new').check_password(NEW))

    # --- Changement --------------------------------------------------------------------------------------------

    def test_change_from_the_screen(self):
        for actor, user in ((self.admin, self.target), (self.root, self.admin), (self.root, self.other_root)):
            with self.subTest(actor=actor.username, user=user.username):
                self.assertRedirects(self.change(actor, user), reverse('user_detail', args=[user.pk]))
                self.assertTrue(fresh(user).check_password(NEW))

    def test_mismatch_changes_nothing(self):
        response = self.change(self.admin, self.target, second='autre')
        self.assertEqual(response.status_code, 200)
        self.assertIn('new_password2', response.context['form'].errors)
        self.assertTrue(fresh(self.target).check_password('pass'))

    def test_own_password_is_changed_in_my_profile(self):
        self.assertRedirects(self.change(self.admin, self.admin), reverse('my_profile'))
        self.assertTrue(fresh(self.admin).check_password('pass'))

    def test_deleted_account_is_not_found(self):
        CustomUser.objects.filter(pk=self.target.pk).update(is_deleted=True, deleted_at='2026-01-01T00:00:00Z')
        self.assertEqual(self.change(self.admin, self.target).status_code, 404)

    def test_superuser_password_is_reserved_to_superusers(self):
        for change in (self.change, self.admin_change):
            with self.subTest(change.__name__):
                self.assertEqual(change(self.admin, self.root).status_code, 403)
                self.assertTrue(fresh(self.root).check_password('pass'))

    def test_account_with_rights_the_actor_lacks(self):
        self.target.user_permissions.add(permission(perms.TICKET_DELETE))
        for active in (True, False):
            CustomUser.objects.filter(pk=self.target.pk).update(is_active=active)
            for change in (self.change, self.admin_change):
                with self.subTest(change.__name__, active=active):
                    self.assertEqual(change(self.admin, self.target).status_code, 403)
                    self.assertTrue(fresh(self.target).check_password('pass'))

    def test_email_follows_the_same_rule(self):
        """L'e-mail reçoit le lien de réinitialisation : le changer donnerait accès au compte."""
        for user, locked in ((self.root, True), (self.target, False)):
            before = fresh(user).email
            self.client.force_login(self.admin)
            url = reverse('user_edit', args=[user.pk])
            self.assertEqual('id="email-locked"' in self.client.get(url).content.decode(), locked)
            self.assertEqual(self.client.post(url, account_data(user, email='x@example.com')).status_code, 302)
            self.assertEqual(fresh(user).email, before if locked else 'x@example.com')
            url = f'/admin/accounts/customuser/{user.pk}/change/'
            data = admin_form_data(self.client.get(url))
            self.assertEqual(self.client.post(url, {**data, 'email': 'y@example.com'}).status_code,
                             200 if locked else 302)
            self.assertEqual(fresh(user).email, before if locked else 'y@example.com')

    def test_inactive_superuser_actor_has_no_privilege(self):
        CustomUser.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertIsNotNone(rights.password_lock_reason(fresh(self.root), self.other_root))

    def test_django_admin_still_works(self):
        for actor, user in ((self.admin, self.target), (self.root, self.other_root)):
            with self.subTest(actor=actor.username):
                self.assertEqual(self.admin_change(actor, user).status_code, 302)
                self.assertTrue(fresh(user).check_password(NEW))

    # --- Bouton ------------------------------------------------------------------------------------------------

    def test_button(self):
        for name in ('user_detail', 'user_edit'):
            for actor, user, shown in ((self.admin, self.target, True), (self.admin, self.root, False),
                                       (self.admin, self.admin, False), (self.root, self.other_root, True)):
                with self.subTest(name, actor=actor.username, user=user.username):
                    self.client.force_login(actor)
                    found = 'data-action="user-password"' in self.client.get(
                        reverse(name, args=[user.pk])).content.decode()
                    self.assertEqual(found, shown)

    def test_reasons_are_translated(self):
        from django.utils import translation
        for language, text in (('nl', 'Alleen een superuser'), ('en', 'Only a superuser'), ('ar', 'لا يمكن')):
            with translation.override(language):
                self.assertIn(text, rights.password_lock_reason(self.admin, self.root))
