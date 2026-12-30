"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : licensing
Description : Phase 5 du chantier « Permissions » : écrans des modules et des licences sous permissions Django.
              Protocole § 6.1 pour chaque route et chaque méthode (anonyme, sans droit, droit individuel, droit via un
              groupe, superutilisateur, compte inactif ou supprimé, groupes par défaut), et rendu des formulaires et
              boutons de la liste des modules selon les permissions (présence et absence). Le Portail n'est jamais
              appelé : ses services sont simulés.
"""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser
from licensing.models import Plugin

LOGIN = '/auth/login/'
EVERYTHING = tuple(sorted(perms.DEFAULT_GROUP_PERMISSIONS[perms.GROUP_ADMINISTRATOR]))
INSTALL = (perms.MODULE_INSTALL, perms.LICENSE_ACTIVATE)
SYNC_THEN_DASHBOARD = (perms.PORTAL_SYNC, perms.DASHBOARD_VIEW)


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def bare_user(username, *labels):
    """Compte sans aucun groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=username, password='pass', role='manager')
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in set(labels)])
    return user


class Data:
    counter = 0

    @classmethod
    def next(cls):
        cls.counter += 1
        return cls.counter

    @classmethod
    def plugin(cls):
        n = cls.next()
        return Plugin.objects.create(name=f'Module {n}', slug=f'module-{n}', python_path=f'module_{n}',
                                     license_key=f'KEY-{n}', is_active=True)


D = Data

# (libellé, nom de la route, méthode, fabrique d'URL, données du POST, permissions exigées, statut si autorisé)
ROUTES = [
    ('plugin_list', 'plugin_list', 'get', lambda: reverse('plugin_list'), None, (perms.PLUGIN_VIEW,), 200),
    # Activation d'une clé : ramène à la liste des modules.
    ('plugin_list', 'plugin_list', 'post', lambda: reverse('plugin_list'), {'license_key': 'ABC'},
     (perms.PLUGIN_VIEW, perms.LICENSE_ACTIVATE), 302),
    ('plugin_dashboard_toggle', 'plugin_dashboard_toggle', 'post',
     lambda: reverse('plugin_dashboard_toggle', args=[D.plugin().pk]), {'show': '1'},
     (perms.PLUGIN_CHANGE, perms.PLUGIN_VIEW), 302),
    ('plugin_dashboard_toggle', 'plugin_dashboard_toggle', 'get',
     lambda: reverse('plugin_dashboard_toggle', args=[D.plugin().pk]), None,
     (perms.PLUGIN_CHANGE, perms.PLUGIN_VIEW), 302),
    # Le flux d'installation valide et active la clé, puis installe le module.
    ('plugin_install_stream', 'plugin_install_stream', 'get',
     lambda: f"{reverse('plugin_install_stream')}?license_key=KEY", None, INSTALL, 200),
    ('plugin_uninstall_stream', 'plugin_uninstall_stream', 'get',
     lambda: f"{reverse('plugin_uninstall_stream')}?slug={D.plugin().slug}", None, (perms.MODULE_UNINSTALL,), 200),
    ('api_check_sync', 'api_check_sync', 'get', lambda: reverse('api_check_sync'), None, (perms.PORTAL_SYNC,), 200),
    # Synchronisation manuelle : ramène au tableau de bord.
    ('sync_portal', 'sync_portal', 'get', lambda: reverse('sync_portal'), None, SYNC_THEN_DASHBOARD, 302),
]

DECLARED = {
    'plugin_list': ((perms.PLUGIN_VIEW, perms.LICENSE_ACTIVATE),
                    {'GET': (perms.PLUGIN_VIEW,), 'POST': (perms.PLUGIN_VIEW, perms.LICENSE_ACTIVATE)}),
    'plugin_dashboard_toggle': ((perms.PLUGIN_CHANGE, perms.PLUGIN_VIEW), {}),
    'plugin_install_stream': (INSTALL, {}),
    'plugin_uninstall_stream': ((perms.MODULE_UNINSTALL,), {}),
    'api_check_sync': ((perms.PORTAL_SYNC,), {}),
    'sync_portal': (SYNC_THEN_DASHBOARD, {}),
}


class PortalSimulatedMixin:
    """Le Portail n'est jamais appelé : activation, validation et synchronisation simulées."""

    def setUp(self):
        super().setUp()
        for target, value in (
            ('licensing.views.LicenseService.activate_plugin', {'success': False, 'error': 'simulé'}),
            ('licensing.views.LicenseService.validate_key_with_portal', {'success': False, 'error': 'simulé'}),
            ('licensing.views.LicenseService.sync_with_portal', {'success': True}),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LicensingViewsAccessTestCase(PortalSimulatedMixin, TestCase):
    """§ 6.1 pour chaque route et chaque méthode des écrans des modules."""

    def call(self, method, url, data, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        if method == 'get':
            return self.client.get(url)
        return self.client.post(url, data or {})

    def assertAllowed(self, label, method, url, data, expected, user):
        response = self.call(method, url, data, user)
        self.assertEqual(response.status_code, expected, f'{label} {method.upper()} {url}')
        if expected == 302:
            self.assertFalse(response.url.startswith(LOGIN), response.url)

    def routes(self):
        for label, name, method, make_url, data, required, expected in ROUTES:
            yield f'{label} {method.upper()}', name, method, make_url, data, required, expected

    def test_anonymous_is_sent_to_login(self):
        for label, _name, method, make_url, data, _required, _expected in self.routes():
            with self.subTest(route=label):
                url = make_url()
                response = self.call(method, url, data)
                self.assertEqual(response.status_code, 302)
                parts = urlsplit(response.url)
                self.assertEqual(parts.path, LOGIN)
                self.assertEqual(parse_qs(parts.query)['next'], [url])

    def test_without_one_required_permission_gets_403(self):
        for label, _name, method, make_url, data, required, _expected in self.routes():
            for missing in required:
                with self.subTest(route=label, missing=missing):
                    user = bare_user(f'l_none_{D.next()}', *[p for p in EVERYTHING if p != missing])
                    self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_individual_permissions(self):
        for label, _name, method, make_url, data, required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url(), data, expected, bare_user(f'l_ind_{D.next()}', *required))

    def test_permissions_through_a_group(self):
        for label, _name, method, make_url, data, required, expected in self.routes():
            with self.subTest(route=label):
                group = Group.objects.create(name=f'Groupe L{D.next()}')
                group.permissions.add(*[permission(p) for p in set(required)])
                user = bare_user(f'l_grp_{D.next()}')
                user.groups.add(group)
                self.assertAllowed(label, method, make_url(), data, expected, user)

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='l_root', email='root@example.com', password='pass')
        for label, _name, method, make_url, data, _required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url(), data, expected, root)

    def test_inactive_or_deleted_user_with_permissions_is_refused(self):
        for label, _name, method, make_url, data, required, _expected in self.routes():
            with self.subTest(route=label, account='inactif'):
                user = bare_user(f'l_off_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                response = self.call(method, make_url(), data, user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(route=label, account='supprimé'):
                user = bare_user(f'l_del_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        """Administrateur : tout. Gestionnaire et Technicien : rien."""
        admin = CustomUser.objects.create_user(username='l_admin', password='pass', role='admin')
        others = [CustomUser.objects.create_user(username=f'l_{role}', password='pass', role=role)
                  for role in ('manager', 'technician')]
        for label, _name, method, make_url, data, _required, expected in self.routes():
            with self.subTest(route=label, role='admin'):
                self.assertAllowed(label, method, make_url(), data, expected, admin)
            for user in others:
                with self.subTest(route=label, role=user.role):
                    self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_refused_activation_does_not_reach_the_portal(self):
        from licensing.views import LicenseService
        user = bare_user('l_no_activation', *[p for p in EVERYTHING if p != perms.LICENSE_ACTIVATE])
        self.call('post', reverse('plugin_list'), {'license_key': 'ABC'}, user)
        LicenseService.activate_plugin.assert_not_called()

    def test_required_permissions_are_declared(self):
        urls = {name: make_url for _label, name, _method, make_url, _data, _required, _expected in ROUTES}
        self.assertEqual(set(urls), set(DECLARED))
        for name, (every, by_method) in DECLARED.items():
            with self.subTest(view=name):
                view = resolve(urlsplit(urls[name]()).path).func
                self.assertEqual(view.required_permissions, tuple(sorted(set(every))))
                self.assertEqual({method: tuple(sorted(values)) for method, values
                                  in view.required_permissions_by_method.items()},
                                 {method: tuple(sorted(values)) for method, values in by_method.items()})


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class PluginListElementsTestCase(PortalSimulatedMixin, TestCase):
    """Formulaires et boutons de la liste des modules : présents si et seulement si l'action est permise."""

    def setUp(self):
        super().setUp()
        self.plugin = D.plugin()

    def elements(self):
        """(élément, marqueur dans le HTML, permissions qui font apparaître l'élément)"""
        return [
            ('activer et installer un module', 'id="activation-form"', INSTALL),
            ('afficher sur le tableau de bord', f'action="{reverse("plugin_dashboard_toggle", args=[self.plugin.pk])}"',
             (perms.PLUGIN_CHANGE,)),
            ('désinstaller un module', 'onclick="uninstallPlugin(', (perms.MODULE_UNINSTALL,)),
        ]

    def render(self, *labels):
        self.client.force_login(bare_user(f'l_el_{D.next()}', perms.PLUGIN_VIEW, *labels))
        response = self.client.get(reverse('plugin_list'))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_element_is_shown_with_its_permissions(self):
        for label, marker, needed in self.elements():
            with self.subTest(element=label):
                self.assertIn(marker, self.render(*needed))

    def test_element_is_hidden_without_one_of_its_permissions(self):
        for label, marker, needed in self.elements():
            for missing in needed:
                with self.subTest(element=label, missing=missing):
                    self.assertNotIn(marker, self.render(*[p for p in needed if p != missing]))

    def test_administrator_sees_every_element_as_today(self):
        self.client.force_login(CustomUser.objects.create_user(username='l_el_admin', password='pass', role='admin'))
        html = self.client.get(reverse('plugin_list')).content.decode()
        for label, marker, _needed in self.elements():
            with self.subTest(element=label):
                self.assertIn(marker, html)
