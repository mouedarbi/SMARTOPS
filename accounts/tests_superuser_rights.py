"""
Fichier : tests_superuser_rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Les droits d'un superutilisateur (groupes, permissions, statuts, droits temporaires, suppression) ne se
              modifient que par un superutilisateur actif ; personne ne modifie ses propres droits. L'écran affiche
              ces champs en lecture seule, avec la raison ; mêmes refus dans le service et l'administration Django.
"""

from datetime import timedelta

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser, TemporaryGrant
from accounts.rights import RightsError
from accounts.tests_rights import admin_form_data, fresh, permission

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
SUPERUSER_ONLY = "Seul un superutilisateur peut modifier les droits d'un superutilisateur."


@override_settings(**FAST)
class SuperuserRightsTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='su_root', email='r@example.com', password='pass')
        self.other_root = CustomUser.objects.create_superuser(username='su_other', email='o@example.com',
                                                              password='pass')
        # Administrateur : gère les droits (groupe Administrateur) sans être superutilisateur.
        self.admin = CustomUser.objects.create_user(username='su_admin', password='pass', role='admin',
                                                    is_staff=True)
        self.target = CustomUser.objects.create_user(username='su_target', password='pass', role='technician')
        self.crew = Group.objects.create(name='Équipe SU')
        self.managers = Group.objects.get(name=perms.GROUP_MANAGER)

    # --- Service -----------------------------------------------------------------------------------------------

    def test_lock_reason(self):
        self.assertIsNone(rights.rights_lock_reason(self.admin, self.target))
        self.assertIsNone(rights.rights_lock_reason(self.root, self.other_root))
        self.assertIsNone(rights.rights_lock_reason(self.admin, CustomUser(username='su_new')))
        self.assertEqual(rights.rights_lock_reason(self.admin, self.root), SUPERUSER_ONLY)
        self.assertEqual(rights.rights_lock_reason(self.root, self.root), "Personne ne peut modifier ses propres droits.")

    def test_non_superuser_changes_nothing_on_a_superuser(self):
        attempts = {
            'groupe ajouté': lambda: rights.check_user_change(self.admin, self.root, add_groups=[self.crew]),
            'retrait seul': lambda: rights.check_account_save(self.admin, self.root, flags={'is_active': True},
                                                              groups=[]),
            'désactivation': lambda: rights.check_user_change(self.admin, self.root, flags={'is_active': False}),
            'droit temporaire': lambda: rights.grant_temporary(
                self.admin, self.root, group=self.managers, ends_at=timezone.now() + timedelta(days=1), reason='x'),
        }
        for name, attempt in attempts.items():
            with self.subTest(name), self.assertRaises(RightsError) as raised:
                attempt()
            self.assertEqual(str(raised.exception), SUPERUSER_ONLY)
        self.assertFalse(TemporaryGrant.objects.filter(user=self.root).exists())

    def test_inactive_or_deleted_superuser_stays_protected(self):
        CustomUser.objects.filter(pk=self.other_root.pk).update(is_active=False)
        with self.assertRaises(RightsError):
            rights.check_user_change(self.admin, fresh(self.other_root), add_groups=[self.crew])

    def test_revoking_a_superusers_temporary_grant(self):
        grant = rights.grant_temporary(self.root, self.other_root, group=self.crew,
                                       ends_at=timezone.now() + timedelta(days=1), reason='x')
        with self.assertRaises(RightsError):
            rights.revoke_temporary(self.admin, grant)
        rights.revoke_temporary(self.root, grant)
        self.assertIsNotNone(TemporaryGrant.objects.get(pk=grant.pk).revoked_at)

    def test_superuser_manages_another_superuser_and_those_below(self):
        rights.check_account_save(self.root, self.other_root, flags={'is_active': False}, groups=[self.crew])
        rights.check_user_change(self.root, self.target, add_groups=[self.crew])
        rights.check_user_change(self.admin, self.target, add_groups=[self.crew])  # en dessous : inchangé

    def test_an_inactive_superuser_is_not_a_superuser_actor(self):
        CustomUser.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(rights.rights_lock_reason(fresh(self.root), self.other_root), SUPERUSER_ONLY)
        with self.assertRaises(RightsError):
            rights.check_user_change(fresh(self.root), self.other_root, add_groups=[self.crew])

    # --- Écrans ------------------------------------------------------------------------------------------------

    def edit_page(self, actor, user):
        self.client.force_login(actor)
        return self.client.get(reverse('user_edit', args=[user.pk]))

    def test_edit_screen_is_read_only_with_the_reason(self):
        response = self.edit_page(self.admin, self.root)
        self.assertContains(response, 'id="rights-locked"')
        self.assertContains(response, "Seul un superutilisateur peut modifier les droits d&#x27;un superutilisateur.")
        self.assertContains(response, 'id="user-groups-field" disabled')
        self.assertContains(response, 'id="user-permissions-field" disabled')
        form = response.context['form']
        self.assertTrue(all(form.fields[name].disabled for name in ('groups', 'user_permissions', 'is_active')))

    def test_edit_screen_is_editable_otherwise(self):
        for actor, user in ((self.root, self.other_root), (self.admin, self.target), (self.root, self.target)):
            with self.subTest(actor=actor.username, user=user.username):
                response = self.edit_page(actor, user)
                self.assertNotContains(response, 'id="rights-locked"')
                self.assertNotContains(response, 'id="user-groups-field" disabled')
                self.assertFalse(response.context['form'].fields['groups'].disabled)

    def test_values_sent_anyway_are_ignored(self):
        from accounts.tests_screens import account_data
        before = set(self.root.groups.values_list('pk', flat=True))
        self.client.force_login(self.admin)
        self.client.post(reverse('user_edit', args=[self.root.pk]),
                         account_data(self.root, groups=[str(self.crew.pk)], user_permissions=[
                             str(permission(perms.CLIENT_VIEW).pk)], is_active=None))
        root = fresh(self.root)
        self.assertEqual(set(root.groups.values_list('pk', flat=True)), before)
        self.assertFalse(root.user_permissions.exists())
        self.assertTrue(root.is_active)

    def test_superuser_edits_another_superuser_from_the_screen(self):
        from accounts.tests_screens import account_data
        self.client.force_login(self.root)
        response = self.client.post(reverse('user_edit', args=[self.other_root.pk]),
                                    account_data(self.other_root, groups=[str(self.crew.pk)], is_superuser='on'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(fresh(self.other_root).groups.values_list('name', flat=True)), ['Équipe SU'])

    def test_temporary_grant_section_and_deletion(self):
        self.client.force_login(self.admin)
        detail = self.client.get(reverse('user_detail', args=[self.root.pk]))
        self.assertNotContains(detail, 'id="temporary-grant-form"')
        self.assertContains(self.client.get(reverse('user_detail', args=[self.target.pk])), 'id="temporary-grant-form"')
        response = self.client.post(reverse('user_delete', args=[self.other_root.pk]), follow=True)
        self.assertContains(response, "Seul un superutilisateur peut modifier les droits d&#x27;un superutilisateur.")
        self.assertFalse(fresh(self.other_root).is_deleted)
        self.client.force_login(self.root)
        self.assertContains(self.client.get(reverse('user_detail', args=[self.other_root.pk])),
                            'id="temporary-grant-form"')
        self.client.post(reverse('user_delete', args=[self.other_root.pk]))
        self.assertTrue(fresh(self.other_root).is_deleted)

    def test_django_admin_applies_the_same_rule(self):
        url = f'/admin/accounts/customuser/{self.root.pk}/change/'
        self.client.force_login(self.admin)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        data = admin_form_data(page)
        data['groups'] = [str(self.crew.pk)]
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertIn(SUPERUSER_ONLY, list(response.context['adminform'].form.non_field_errors()))
        self.assertFalse(fresh(self.root).groups.filter(pk=self.crew.pk).exists())

    def test_reason_is_translated(self):
        for language, text in (('nl', 'Alleen een superuser kan de rechten van een superuser wijzigen.'),
                               ('en', 'Only a superuser can change the permissions of a superuser.')):
            self.admin.language = language
            self.admin.save()
            self.assertContains(self.edit_page(self.admin, self.root), text, msg_prefix=language)
