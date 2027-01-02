"""
Fichier : tests_permission_grid.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Grille des permissions (rôles et utilisateurs) : droits utiles seulement, droits non accordables grisés
              avec la raison, suppression définitive d'une intervention réservée au superutilisateur, droits donnés
              par un groupe cochés sans devenir individuels.
"""

from datetime import timedelta

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser
from accounts.rights import RightsError
from accounts.rights_display import all_permissions, permission_code
from accounts.tests_rights import fresh, permission
from accounts.tests_screens import account_data

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])


@override_settings(**FAST)
class PermissionGridTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='gr_root', email='r@example.com', password='pass')
        self.admin = CustomUser.objects.create_user(username='gr_admin', password='pass', role='admin')
        self.target = CustomUser.objects.create_user(username='gr_target', password='pass', role=None)
        self.group = Group.objects.create(name='Lecteurs')
        self.managers = Group.objects.get(name=perms.GROUP_MANAGER)

    def rows(self, actor, url):
        self.client.force_login(actor)
        response = self.client.get(url)
        return {row['code']: row for module in response.context['form'].permission_modules()
                for row in module['permissions']}, response.content.decode()

    def box(self, html, code):
        """Attributs de la case de la permission `code`, sans ses classes CSS."""
        before, after = html.split(f'data-code="{code}"')
        return before.rsplit('<input', 1)[1] + after.split(' class=', 1)[0]

    def urls(self):
        return (reverse('group_create'), reverse('group_edit', args=[self.group.pk]), reverse('user_create'),
                reverse('user_edit', args=[self.target.pk]))

    def test_only_useful_permissions_are_offered(self):
        offered = {permission_code(p) for p in all_permissions()}
        self.assertEqual(offered, set(perms.all_permissions()) - {perms.GROUP_CHANGE})
        for group in Group.objects.all():  # tout ce qu'un rôle par défaut donne reste visible
            self.assertLessEqual({permission_code(p) for p in group.permissions.all()}, offered)

    def test_superuser_only_right_is_locked_for_everyone(self):
        for actor in (self.root, self.admin):
            for url in self.urls():
                with self.subTest(actor=actor.username, url=url):
                    rows, html = self.rows(actor, url)
                    self.assertEqual(str(rows[perms.TICKET_DELETE]['locked']), 'réservé au superutilisateur')
                    self.assertIn(' disabled', self.box(html, perms.TICKET_DELETE))
                    self.assertEqual([code for code, row in rows.items() if row['locked']], [perms.TICKET_DELETE])

    def test_rights_the_actor_lacks_are_locked(self):
        actor = CustomUser.objects.create_user(username='gr_small', password='pass', role=None)
        owned = {perms.USER_VIEW, perms.USER_CHANGE, perms.MANAGE_USER_PERMISSIONS, perms.MANAGE_GROUPS,
                 perms.GROUP_VIEW, perms.CLIENT_VIEW}
        actor.user_permissions.add(*[permission(code) for code in owned])
        for url in (reverse('group_create'), reverse('user_edit', args=[self.target.pk])):
            with self.subTest(url=url):
                rows, html = self.rows(actor, url)
                self.assertEqual({code for code, row in rows.items() if not row['locked']}, owned)
                self.assertEqual(str(rows[perms.CLIENT_ADD]['locked']), 'vous ne possédez pas ce droit')
                self.assertIn(' disabled', self.box(html, perms.CLIENT_ADD))
                self.assertNotIn(' disabled', self.box(html, perms.CLIENT_VIEW))

    def test_a_right_already_held_can_be_removed(self):
        self.group.permissions.add(permission(perms.TICKET_DELETE))
        self.target.user_permissions.add(permission(perms.TICKET_DELETE))
        for url in (reverse('group_edit', args=[self.group.pk]), reverse('user_edit', args=[self.target.pk])):
            rows, html = self.rows(self.admin, url)
            self.assertTrue(rows[perms.TICKET_DELETE]['checked'])
            self.assertNotIn(' disabled', self.box(html, perms.TICKET_DELETE))
        self.client.post(reverse('group_edit', args=[self.group.pk]), {'name': 'Lecteurs', 'permissions': []})
        self.client.post(reverse('user_edit', args=[self.target.pk]), account_data(self.target, user_permissions=[]))
        self.assertFalse(self.group.permissions.exists())
        self.assertFalse(fresh(self.target).user_permissions.exists())

    def test_superuser_only_right_is_never_granted(self):
        attempts = {
            'rôle': lambda: rights.grant_group_permission(self.root, self.group, perms.TICKET_DELETE),
            'utilisateur': lambda: rights.grant_user_permission(self.root, self.target, perms.TICKET_DELETE),
            'temporaire': lambda: rights.grant_temporary(self.root, self.target, permission=perms.TICKET_DELETE,
                                                         ends_at=timezone.now() + timedelta(days=1), reason='x'),
        }
        for name, attempt in attempts.items():
            with self.subTest(name), self.assertRaisesMessage(RightsError, 'Droit réservé au superutilisateur'):
                attempt()
        self.client.force_login(self.root)
        response = self.client.post(reverse('group_create'), {
            'name': 'Supprimeurs', 'permissions': [str(permission(perms.TICKET_DELETE).pk)]})
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(Group.objects.filter(name='Supprimeurs').exists())
        offered = self.client.get(reverse('user_detail', args=[self.target.pk])).context['grant_form']
        self.assertFalse(offered.fields['permission'].queryset.filter(codename='delete_maintenanceticket').exists())
        self.assertTrue(self.root.has_perm(perms.TICKET_DELETE))

    def test_group_rights_are_checked_but_not_individual(self):
        self.target.groups.add(self.managers)
        rows, html = self.rows(self.admin, reverse('user_edit', args=[self.target.pk]))
        box = self.box(html, perms.CLIENT_VIEW)
        self.assertIn(' checked', box)
        self.assertIn(' disabled', box)  # non envoyé par le navigateur
        self.assertNotIn('data-individual', box)
        self.assertIn(self.managers.pk, rows[perms.CLIENT_VIEW]['groups'])
        self.assertNotIn(' checked', self.box(html, perms.USER_VIEW))

    def test_individual_right_also_given_by_a_group_is_not_lost(self):
        self.target.groups.add(self.managers)
        self.target.user_permissions.add(permission(perms.CLIENT_VIEW))
        _rows, html = self.rows(self.admin, reverse('user_edit', args=[self.target.pk]))
        box = self.box(html, perms.CLIENT_VIEW)
        self.assertIn('data-individual="1"', box)
        self.assertNotIn(' disabled', box)  # envoyé : le droit individuel est conservé

    def test_reasons_are_translated(self):
        for language, text in (('nl', 'voorbehouden aan de superuser'), ('en', 'superuser only'),
                               ('ar', 'مخصص للمستخدم الفائق')):
            self.root.language = language
            self.root.save()
            self.assertIn(text, self.rows(self.root, reverse('group_create'))[1])
