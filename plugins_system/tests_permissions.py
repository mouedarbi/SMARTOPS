"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Description : Phase 9 du chantier « Permissions », décision D13 : clé facultative `permission` des entrées de menu
              des modules (register_menu_items), une permission ou une liste de permissions toutes exigées. Sans
              clé, l'entrée reste visible comme avant. Compte inactif ou supprimé : entrée masquée.
"""

from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser
from plugins_system.context_processors import plugin_menus
from plugins_system.testing import FakeModuleMixin, hookimpl


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


class Menus:
    @hookimpl
    def register_menu_items(self):
        return [
            {'label': 'Libre', 'url': '/app/fake_module/libre/', 'icon': 'la-cube'},
            {'label': 'Clients', 'url': '/app/fake_module/clients/', 'icon': 'la-cube',
             'permission': perms.CLIENT_VIEW},
            {'label': 'Double', 'url': '/app/fake_module/double/', 'icon': 'la-cube',
             'permission': [perms.CLIENT_VIEW, perms.TICKET_VIEW]},
        ]


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ModuleMenuPermissionTestCase(FakeModuleMixin, TestCase):

    def setUp(self):
        self.register_module(Menus())

    def labels(self, user):
        request = RequestFactory().get('/')
        if user is not None:
            request.user = user
        return [item['label'] for item in plugin_menus(request)['plugin_menus']]

    def account(self, *labels):
        user = CustomUser.objects.create_user(username=f'p_{CustomUser.objects.count()}', password='pass',
                                              role='manager')
        user.groups.clear()
        user.user_permissions.add(*[permission(label) for label in labels])
        return CustomUser.objects.get(pk=user.pk)

    def test_entry_without_permission_stays_visible(self):
        self.assertEqual(self.labels(None), ['Libre'])
        self.assertEqual(self.labels(AnonymousUser()), ['Libre'])
        self.assertEqual(self.labels(self.account()), ['Libre'])

    def test_single_permission(self):
        self.assertEqual(self.labels(self.account(perms.CLIENT_VIEW)), ['Libre', 'Clients'])

    def test_every_permission_of_a_list_is_required(self):
        self.assertEqual(self.labels(self.account(perms.TICKET_VIEW)), ['Libre'])
        self.assertEqual(self.labels(self.account(perms.CLIENT_VIEW, perms.TICKET_VIEW)), ['Libre', 'Clients', 'Double'])

    def test_permission_through_a_group_and_superuser(self):
        group = Group.objects.create(name='Lecteurs de clients')
        group.permissions.add(permission(perms.CLIENT_VIEW))
        user = self.account()
        user.groups.add(group)
        self.assertEqual(self.labels(CustomUser.objects.get(pk=user.pk)), ['Libre', 'Clients'])
        root = CustomUser.objects.create_superuser(username='p_root', email='r@example.com', password='pass')
        self.assertEqual(self.labels(root), ['Libre', 'Clients', 'Double'])

    def test_inactive_or_deleted_account_loses_protected_entries(self):
        for values in ({'is_active': False}, {'is_deleted': True, 'deleted_at': timezone.now()}):
            with self.subTest(values=values):
                user = self.account(perms.CLIENT_VIEW, perms.TICKET_VIEW)
                CustomUser.objects.filter(pk=user.pk).update(**values)
                self.assertEqual(self.labels(CustomUser.objects.get(pk=user.pk)), ['Libre'])

    def test_default_groups(self):
        manager = CustomUser.objects.create_user(username='p_mgr', password='pass', role='manager')
        technician = CustomUser.objects.create_user(username='p_tech', password='pass', role='technician')
        self.assertEqual(self.labels(manager), ['Libre', 'Clients', 'Double'])
        self.assertEqual(self.labels(technician), ['Libre'])

    def test_menu_rendering(self):
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Ma Société'
        config.save()
        self.client.force_login(self.account(perms.CLIENT_VIEW))
        html = self.client.get(reverse('my_profile')).content.decode()
        self.assertIn('href="/app/fake_module/libre/"', html)
        self.assertIn('href="/app/fake_module/clients/"', html)
        self.assertNotIn('href="/app/fake_module/double/"', html)
