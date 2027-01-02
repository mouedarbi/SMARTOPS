"""
Fichier : tests_module_rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Droits des modules. Droits par défaut à la première installation (déclaration de l'AppConfig, sinon
              tout à l'Administrateur), une seule fois, jamais une permission d'une autre application ; permissions
              d'un module non chargé (désactivé ou désinstallé) absentes des écrans mais conservées à l'enregistrement
              d'un rôle ou d'un utilisateur ; clé `permission` des droplets et des blocs de fiche.
"""

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models.signals import post_migrate
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts import permissions as perms
from accounts.models import CustomUser, ModuleRightsInitialization, PermissionChange
from accounts.module_rights import ALL, apply_module_defaults
from inventory.models import Client
from plugins_system.templatetags.module_hooks import module_panels, shown_droplets
from plugins_system.testing import FakeModuleMixin, hookimpl
from plugins_system.tests_hooks import TEMPLATES

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
LABEL = 'module_fictif'


class FakeModuleConfig:
    """AppConfig d'un module installé (nom = étiquette), avec sa déclaration de droits par défaut."""

    def __init__(self, **declaration):
        self.label = self.name = LABEL
        self.models_module = None  # les récepteurs post_migrate de Django ignorent alors ce faux module
        for key, value in declaration.items():
            setattr(self, key, value)


def module(**declaration):
    return FakeModuleConfig(**declaration)


def module_permissions():
    """Permissions d'un module : un modèle (consulter, modifier) et une permission métier."""
    content_type, _ = ContentType.objects.get_or_create(app_label=LABEL, model='releve')
    return {codename: Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                       defaults={'name': codename})[0]
            for codename in ('view_releve', 'change_releve', 'valider_releve')}


def codes(group_name):
    return set(Group.objects.get(name=group_name).permissions.filter(
        content_type__app_label=LABEL).values_list('codename', flat=True))


@override_settings(DYNAMIC_PLUGIN_APPS=[LABEL], **FAST)
class ModuleDefaultRightsTestCase(TestCase):

    def setUp(self):
        self.permissions = module_permissions()

    def test_without_declaration_the_administrator_receives_everything(self):
        self.assertTrue(apply_module_defaults(module()))
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), set(self.permissions))
        self.assertEqual(codes(perms.GROUP_MANAGER), set())
        self.assertEqual(codes(perms.GROUP_TECHNICIAN), set())

    def test_declaration_per_role(self):
        apply_module_defaults(module(default_role_permissions={
            perms.GROUP_MANAGER: ['view_releve', f'{LABEL}.valider_releve'],
            perms.GROUP_TECHNICIAN: ['view_releve'],
        }))
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), set(self.permissions))
        self.assertEqual(codes(perms.GROUP_MANAGER), {'view_releve', 'valider_releve'})
        self.assertEqual(codes(perms.GROUP_TECHNICIAN), {'view_releve'})

    def test_declaration_can_restrict_the_administrator(self):
        apply_module_defaults(module(default_role_permissions={perms.GROUP_ADMINISTRATOR: ['view_releve']}))
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), {'view_releve'})
        apply_module_defaults(module())  # déjà appliqué : rien ne change
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), {'view_releve'})

    def test_never_a_permission_of_another_application(self):
        before = set(Group.objects.get(name=perms.GROUP_TECHNICIAN).permissions.values_list('pk', flat=True))
        apply_module_defaults(module(default_role_permissions={
            perms.GROUP_TECHNICIAN: ['maintenance.delete_maintenanceticket', 'accounts.manage_user_permissions'],
            'Rôle inconnu': ALL,
        }))
        after = set(Group.objects.get(name=perms.GROUP_TECHNICIAN).permissions.values_list('pk', flat=True))
        self.assertEqual(after, before)
        self.assertFalse(Group.objects.filter(name='Rôle inconnu').exists())

    def test_never_a_role_created_by_the_administrator(self):
        custom = Group.objects.create(name='Chef de chantier')
        apply_module_defaults(module(default_role_permissions={'Chef de chantier': ALL}))
        self.assertFalse(custom.permissions.exists())

    def test_a_missing_default_role_is_not_recreated(self):
        Group.objects.filter(name=perms.GROUP_TECHNICIAN).delete()
        self.assertTrue(apply_module_defaults(module(default_role_permissions={perms.GROUP_TECHNICIAN: ALL})))
        self.assertFalse(Group.objects.filter(name=perms.GROUP_TECHNICIAN).exists())
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), set(self.permissions))

    def test_only_the_modules_own_codenames(self):
        other = Permission.objects.get(content_type__app_label='maintenance', codename='delete_maintenanceticket')
        apply_module_defaults(module(default_role_permissions={
            perms.GROUP_MANAGER: ['delete_maintenanceticket', 'inventory.view_releve', 'change_releve']}))
        manager = Group.objects.get(name=perms.GROUP_MANAGER)
        self.assertFalse(manager.permissions.filter(pk=other.pk).exists())
        self.assertEqual(codes(perms.GROUP_MANAGER), {'change_releve'})  # préfixe d'une autre application : rien

    def test_applied_once_even_after_reinstallation(self):
        apply_module_defaults(module(default_role_permissions={perms.GROUP_MANAGER: ['view_releve']}))
        # L'administrateur retire ce droit au Gestionnaire ; une réinstallation ne le redonne pas.
        Group.objects.get(name=perms.GROUP_MANAGER).permissions.remove(self.permissions['view_releve'])
        self.assertFalse(apply_module_defaults(module(default_role_permissions={perms.GROUP_MANAGER: ['view_releve']})))
        self.assertEqual(codes(perms.GROUP_MANAGER), set())
        self.assertEqual(ModuleRightsInitialization.objects.filter(app_label=LABEL).count(), 1)

    def test_applied_by_post_migrate_for_a_module_only_and_traced(self):
        post_migrate.send(sender=module(), app_config=module(), verbosity=0, interactive=False, using='default',
                          apps=None, plan=None)
        self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), set(self.permissions))
        added = PermissionChange.objects.filter(group__name=perms.GROUP_ADMINISTRATOR, value__startswith=LABEL)
        self.assertEqual(added.count(), 3)
        self.assertTrue(all(change.actor is None for change in added))  # auteur : système
        with override_settings(DYNAMIC_PLUGIN_APPS=[]):
            ModuleRightsInitialization.objects.all().delete()
            Group.objects.get(name=perms.GROUP_ADMINISTRATOR).permissions.remove(*self.permissions.values())
            post_migrate.send(sender=module(), app_config=module(), verbosity=0, interactive=False,
                              using='default', apps=None, plan=None)
            self.assertEqual(codes(perms.GROUP_ADMINISTRATOR), set())  # application du core : rien


@override_settings(**FAST)
class UnloadedModuleRightsTestCase(TestCase):
    """Module désactivé ou désinstallé : ses permissions ne sont plus chargées (module_fictif n'est pas installé)."""

    def setUp(self):
        self.permissions = module_permissions()
        self.root = CustomUser.objects.create_superuser(username='m_root', email='r@example.com', password='pass')
        self.group = Group.objects.create(name='Chef de chantier')
        self.group.permissions.add(self.permissions['view_releve'], Permission.objects.get(
            content_type__app_label='inventory', codename='view_client'))
        self.user = CustomUser.objects.create_user(username='m_user', password='pass', role=None)
        self.user.user_permissions.add(self.permissions['valider_releve'])
        self.user.groups.add(self.group)
        self.client.force_login(self.root)

    def test_hidden_from_grids_and_effective_rights(self):
        for url in (reverse('group_edit', args=[self.group.pk]), reverse('user_edit', args=[self.user.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertNotContains(response, f'data-module="{LABEL}"')
                self.assertNotContains(response, 'valider_releve')
                self.assertNotContains(response, 'view_releve')
        # Fiche : droits effectifs sans le module ; l'historique garde la trace des attributions passées.
        detail = self.client.get(reverse('user_detail', args=[self.user.pk]))
        self.assertEqual([m['app_label'] for m in detail.context['modules']], ['inventory'])
        self.assertContains(detail, f'{LABEL}.valider_releve')
        self.assertContains(self.client.get(reverse('group_edit', args=[self.group.pk])), 'data-module="inventory"')

    def test_kept_when_a_role_is_saved(self):
        response = self.client.post(reverse('group_edit', args=[self.group.pk]), {
            'name': 'Chef de chantier',
            'permissions': [str(Permission.objects.get(content_type__app_label='inventory', codename='view_building').pk)]})
        self.assertEqual(response.status_code, 302)
        kept = set(self.group.permissions.values_list('content_type__app_label', 'codename'))
        self.assertEqual(kept, {(LABEL, 'view_releve'), ('inventory', 'view_building')})

    def test_kept_when_a_user_is_saved(self):
        from accounts.tests_screens import account_data
        history = PermissionChange.objects.count()
        data = account_data(self.user)
        data['user_permissions'] = []  # ce que la grille montre : aucune permission du module masqué
        response = self.client.post(reverse('user_edit', args=[self.user.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(CustomUser.objects.get(pk=self.user.pk).user_permissions.values_list('codename', flat=True)),
                         ['valider_releve'])
        self.assertEqual(PermissionChange.objects.count(), history)  # rien retiré, rien tracé

    def test_forged_values_are_refused(self):
        response = self.client.post(reverse('group_edit', args=[self.group.pk]), {
            'name': 'Chef de chantier', 'permissions': [str(self.permissions['change_releve'].pk)]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.group.permissions.filter(codename='change_releve').exists())
        from accounts.tests_screens import account_data
        data = account_data(self.user)
        data['user_permissions'] = [str(self.permissions['change_releve'].pk)]
        self.assertEqual(self.client.post(reverse('user_edit', args=[self.user.pk]), data).status_code, 200)
        self.assertFalse(CustomUser.objects.get(pk=self.user.pk).user_permissions.filter(codename='change_releve').exists())

    def test_read_only_screen_with_hidden_permissions_still_saves(self):
        from accounts.tests_screens import account_data
        self.user.groups.clear()
        from accounts.tests_rights import permission
        self.user.user_permissions.add(*[permission(code) for code in (
            perms.MANAGE_USER_PERMISSIONS, perms.USER_VIEW, perms.USER_CHANGE)])
        self.client.force_login(self.user)
        data = account_data(self.user)
        data['first_name'] = 'Nouveau'
        response = self.client.post(reverse('user_edit', args=[self.user.pk]), data)
        self.assertEqual(response.status_code, 302)
        user = CustomUser.objects.get(pk=self.user.pk)
        self.assertEqual(user.first_name, 'Nouveau')
        self.assertTrue(user.user_permissions.filter(codename='valider_releve').exists())

    def test_new_account_cannot_receive_a_hidden_permission(self):
        data = {'username': 'm_new', 'email': 'new@example.com', 'language': 'fr', 'is_active': 'on',
                'password': 'Une-phrase-de-passe-42',
                'password_confirm': 'Une-phrase-de-passe-42', 'user_permissions': [str(self.permissions['change_releve'].pk)]}
        self.assertEqual(self.client.post(reverse('user_create'), data).status_code, 200)
        self.assertFalse(CustomUser.objects.filter(username='m_new').exists())
        data['user_permissions'] = []
        self.assertEqual(self.client.post(reverse('user_create'), data).status_code, 302)  # données valides

    def test_not_offered_as_temporary_grant(self):
        detail = self.client.get(reverse('user_detail', args=[CustomUser.objects.create_user(
            username='m_other', password='pass', role=None).pk]))
        offered = detail.context['grant_form'].fields['permission'].queryset
        self.assertFalse(offered.filter(content_type__app_label=LABEL).exists())
        self.assertTrue(offered.filter(content_type__app_label='inventory').exists())


class Extensions:
    @hookimpl
    def register_dashboard_widgets(self, request):
        return [{'title': 'Libre', 'template': 'fake_module/_panel.html', 'key': 'libre'},
                {'title': 'Réservé', 'template': 'fake_module/_panel.html', 'key': 'reserve',
                 'permission': perms.CLIENT_VIEW},
                {'title': 'Double', 'template': 'fake_module/_panel.html', 'key': 'double',
                 'permission': [perms.CLIENT_VIEW, perms.TICKET_VIEW]}]

    @hookimpl
    def register_detail_panels(self, target, obj, request):
        return [{'title': 'Bloc libre', 'template': 'fake_module/_panel.html', 'context': {'label': 'libre'}},
                {'title': 'Bloc réservé', 'template': 'fake_module/_panel.html', 'context': {'label': 'reserve'},
                 'permission': perms.TICKET_VIEW}]


@override_settings(TEMPLATES=TEMPLATES, **FAST)
class ModuleExtensionPermissionTestCase(FakeModuleMixin, TestCase):

    def setUp(self):
        self.register_module(Extensions())
        self.customer = Client.objects.create(name='Client M', address='Rue M', contact_name='M', email='m@m.be')

    def account(self, *labels):
        user = CustomUser.objects.create_user(username=f'x_{CustomUser.objects.count()}', password='pass', role=None)
        for label in labels:
            app_label, codename = label.split('.')
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        return CustomUser.objects.get(pk=user.pk)

    def request(self, user):
        request = RequestFactory().get('/')
        request.user = user
        return request

    def test_droplets_follow_their_permission(self):
        cases = ((self.account(), {'Libre'}), (self.account(perms.CLIENT_VIEW), {'Libre', 'Réservé'}),
                 (self.account(perms.CLIENT_VIEW, perms.TICKET_VIEW), {'Libre', 'Réservé', 'Double'}))
        for user, expected in cases:
            with self.subTest(user=user.username):
                shown = {item['droplet']['title'] for item in shown_droplets(self.request(user))}
                self.assertEqual(shown, expected)

    def test_detail_panels_follow_their_permission(self):
        context = {'request': self.request(self.account())}
        html = module_panels(context, 'client', self.customer)
        self.assertIn('libre', html)
        self.assertNotIn('reserve', html)
        context = {'request': self.request(self.account(perms.TICKET_VIEW))}
        self.assertIn('reserve', module_panels(context, 'client', self.customer))

    def test_droplet_settings_still_list_every_droplet(self):
        from plugins_system.templatetags.module_hooks import droplets_by_module
        titles = {droplet['title'] for _name, droplet in droplets_by_module(self.request(self.account()))}
        self.assertEqual(titles, {'Libre', 'Réservé', 'Double'})
