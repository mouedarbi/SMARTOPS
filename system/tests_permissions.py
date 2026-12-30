"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : system
Description : Phase 6 du chantier « Permissions » : tableau de bord, disposition, configuration et menus sous
              permissions Django. Protocole § 6.1 pour chaque route et chaque méthode (anonyme, sans droit, droit
              individuel, droit via un groupe, superutilisateur, compte inactif ou supprimé, groupes par défaut),
              aiguillage D1 vers l'interface technicien, contenu du tableau de bord, configuration en lecture
              seule, outils de disposition et liens du menu selon les permissions (présence et absence).
"""

import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, Permission
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser
from system.models import SystemConfiguration

LOGIN = '/auth/login/'
# Toutes les permissions des groupes par défaut, sauf l'interface technicien : sans view_dashboard, elle déclenche
# l'aiguillage D1 (testé à part) au lieu du 403.
EVERYTHING = tuple(sorted(
    set().union(*perms.DEFAULT_GROUP_PERMISSIONS.values()) - {perms.TECHNICIAN_PORTAL_ACCESS}))
LAYOUT = json.dumps({'rows': [{'cols': 1, 'cells': [[]]}]})
CONFIG_POST = {'company_name': 'Ma Société', 'company_address': '1 rue de la Paix', 'company_phone': '', 'company_email': '',
               'company_website': '', 'company_vat': ''}


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


counter = iter(range(1, 10 ** 6))


def bare_user(prefix, *labels):
    """Compte sans aucun groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=f'{prefix}_{next(counter)}', password='pass', role='manager')
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in set(labels)])
    return user


# (libellé, nom de la route, méthode, données du POST, permissions exigées, statut si autorisé)
ROUTES = [
    ('dashboard', 'dashboard', 'get', None, (perms.DASHBOARD_VIEW,), 200),
    ('dashboard_layout', 'dashboard_layout', 'post', LAYOUT, (perms.DASHBOARD_LAYOUT_CHANGE,), 200),
    # Le contrôle des droits passe avant celui de la méthode.
    ('dashboard_layout', 'dashboard_layout', 'get', None, (perms.DASHBOARD_LAYOUT_CHANGE,), 405),
    ('system_config', 'system_config', 'get', None, (perms.SYSTEM_CONFIG_VIEW,), 200),
    ('system_config', 'system_config', 'post', CONFIG_POST, (perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE), 302),
]

DECLARED = {
    'dashboard': ((perms.DASHBOARD_VIEW,), {}),
    'dashboard_layout': ((perms.DASHBOARD_LAYOUT_CHANGE,), {}),
    'system_config': ((perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE),
                      {'GET': (perms.SYSTEM_CONFIG_VIEW,),
                       'POST': (perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE)}),
}


class ConfiguredMixin:
    def setUp(self):
        super().setUp()
        config = SystemConfiguration.get_instance()
        config.company_name = 'Ma Société'
        config.save()
        # Le tableau de bord d'un détenteur de licensing.sync_portal appelle le Portail depuis le navigateur seulement.
        patcher = patch('licensing.views.LicenseService.sync_with_portal', return_value={'success': True})
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, method, name, data, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        url = reverse(name)
        if method == 'get':
            return self.client.get(url)
        if isinstance(data, str):
            return self.client.post(url, data, content_type='application/json')
        return self.client.post(url, data or {})


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SystemViewsAccessTestCase(ConfiguredMixin, TestCase):
    """§ 6.1 pour chaque route et chaque méthode du tableau de bord et de la configuration."""

    def assertAllowed(self, label, method, name, data, expected, user):
        response = self.call(method, name, data, user)
        self.assertEqual(response.status_code, expected, f'{label} {method.upper()}')
        if expected == 302:
            self.assertEqual(response.url, reverse(name))

    def test_anonymous_is_sent_to_login(self):
        for label, name, method, data, _required, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                response = self.call(method, name, data)
                self.assertEqual(response.status_code, 302)
                parts = urlsplit(response.url)
                self.assertEqual(parts.path, LOGIN)
                self.assertEqual(parse_qs(parts.query)['next'], [reverse(name)])

    def test_without_one_required_permission_gets_403(self):
        for label, name, method, data, required, _expected in ROUTES:
            for missing in required:
                with self.subTest(route=f'{label} {method}', missing=missing):
                    user = bare_user('s_none', *[p for p in EVERYTHING if p != missing])
                    self.assertEqual(self.call(method, name, data, user).status_code, 403)

    def test_individual_permissions(self):
        for label, name, method, data, required, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                self.assertAllowed(label, method, name, data, expected, bare_user('s_ind', *required))

    def test_permissions_through_a_group(self):
        for label, name, method, data, required, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                group = Group.objects.create(name=f'Groupe S{next(counter)}')
                group.permissions.add(*[permission(p) for p in set(required)])
                user = bare_user('s_grp')
                user.groups.add(group)
                self.assertAllowed(label, method, name, data, expected, user)

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='s_root', email='root@example.com', password='pass')
        for label, name, method, data, _required, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                self.assertAllowed(label, method, name, data, expected, root)

    def test_inactive_or_deleted_user_with_permissions_is_refused(self):
        for label, name, method, data, required, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}', account='inactif'):
                user = bare_user('s_off', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                response = self.call(method, name, data, user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(route=f'{label} {method}', account='supprimé'):
                user = bare_user('s_del', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(method, name, data, user).status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        """Administrateur : tout. Gestionnaire : tableau de bord et configuration, pas la disposition.
        Technicien : renvoyé vers son interface depuis le tableau de bord, refusé ailleurs."""
        users = {role: CustomUser.objects.create_user(username=f's_{role}', password='pass', role=role)
                 for role in ('admin', 'manager', 'technician')}
        for label, name, method, data, _required, expected in ROUTES:
            with self.subTest(route=f'{label} {method}', role='admin'):
                self.assertAllowed(label, method, name, data, expected, users['admin'])
            with self.subTest(route=f'{label} {method}', role='manager'):
                if name == 'dashboard_layout':
                    self.assertEqual(self.call(method, name, data, users['manager']).status_code, 403)
                else:
                    self.assertAllowed(label, method, name, data, expected, users['manager'])
            with self.subTest(route=f'{label} {method}', role='technician'):
                response = self.call(method, name, data, users['technician'])
                if name == 'dashboard':
                    self.assertRedirects(response, reverse('technician_dashboard'), fetch_redirect_response=False)
                else:
                    self.assertEqual(response.status_code, 403)

    def test_refused_layout_is_not_saved(self):
        user = bare_user('s_no_layout', *[p for p in EVERYTHING if p != perms.DASHBOARD_LAYOUT_CHANGE])
        self.call('post', 'dashboard_layout', json.dumps({'rows': [{'cols': 2, 'cells': [[], []]}]}), user)
        self.assertEqual(SystemConfiguration.get_instance().dashboard_layout, {})

    def test_refused_configuration_is_not_saved(self):
        user = bare_user('s_no_config', *[p for p in EVERYTHING if p != perms.SYSTEM_CONFIG_CHANGE])
        self.call('post', 'system_config', {**CONFIG_POST, 'company_name': 'Autre nom'}, user)
        self.assertEqual(SystemConfiguration.get_instance().company_name, 'Ma Société')

    def test_required_permissions_are_declared(self):
        self.assertEqual({name for _label, name, *_rest in ROUTES}, set(DECLARED))
        for name, (every, by_method) in DECLARED.items():
            with self.subTest(view=name):
                view = resolve(reverse(name)).func
                self.assertEqual(view.required_permissions, tuple(sorted(set(every))))
                self.assertEqual({method: tuple(sorted(values)) for method, values
                                  in view.required_permissions_by_method.items()},
                                 {method: tuple(sorted(values)) for method, values in by_method.items()})


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TechnicianPortalRoutingTestCase(ConfiguredMixin, TestCase):
    """D1 : qui a l'interface terrain (permission et statut d'intervenant terrain, phase 7) sans le tableau de bord
    est renvoyé vers son interface, pas refusé. Sans le statut : technician.tests_permissions."""

    def test_portal_without_dashboard_goes_to_the_portal(self):
        user = bare_user('s_portal', perms.TECHNICIAN_PORTAL_ACCESS)
        user.is_field_worker = True
        user.save()
        self.client.force_login(user)
        # La racine mène au tableau de bord, qui renvoie vers l'interface technicien (non suivie : phase 7).
        self.assertRedirects(self.client.get('/'), reverse('dashboard'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('technician_dashboard'),
                             fetch_redirect_response=False)

    def test_portal_with_dashboard_stays_on_the_dashboard(self):
        self.client.force_login(bare_user('s_both', perms.TECHNICIAN_PORTAL_ACCESS, perms.DASHBOARD_VIEW))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_deleted_portal_user_is_refused(self):
        user = bare_user('s_portal_del', perms.TECHNICIAN_PORTAL_ACCESS)
        CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DashboardContentTestCase(ConfiguredMixin, TestCase):
    """Tableau de bord : chaque bloc et chaque lien n'apparaît qu'avec les droits de lire ce qu'il montre."""

    ELEMENTS = [
        # (élément, marqueur, permissions qui le font apparaître, en plus de view_dashboard)
        ('compteur des interventions', 'data-stat="tickets"', (perms.TICKET_VIEW,)),
        ('compteur des équipements', 'data-stat="equipment"', (perms.EQUIPMENT_VIEW,)),
        ('compteur des lieux', 'data-stat="buildings"', (perms.BUILDING_VIEW,)),
        ('compteur des clients', 'data-stat="clients"', (perms.CLIENT_VIEW,)),
        ('dernières interventions', 'id="recent-tickets"', (perms.TICKET_VIEW,)),
        ('synchronisation silencieuse', "fetch('/licensing/api/check-sync/')", (perms.PORTAL_SYNC,)),
        ('lien de mise à jour des modules', 'js-sync-update-link', (perms.PORTAL_SYNC, perms.PLUGIN_VIEW)),
    ]

    def render(self, *labels):
        self.client.force_login(bare_user('s_dash', perms.DASHBOARD_VIEW, *labels))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        return response

    def test_element_is_shown_with_its_permissions(self):
        for label, marker, needed in self.ELEMENTS:
            with self.subTest(element=label):
                self.assertIn(marker, self.render(*needed).content.decode())

    def test_element_is_hidden_without_one_of_its_permissions(self):
        for label, marker, needed in self.ELEMENTS:
            for missing in needed:
                with self.subTest(element=label, missing=missing):
                    others = [p for label2, _m, n in self.ELEMENTS for p in n if p != missing]
                    self.assertNotIn(marker, self.render(*others).content.decode())

    def test_counters_are_not_computed_without_the_right(self):
        from maintenance.tests_permissions import Data as MaintenanceData
        ticket = MaintenanceData.ticket()
        stats = self.render().context['stats']
        self.assertEqual(stats, {})
        self.assertEqual(list(self.render().context['recent_tickets']), [])
        response = self.render(perms.TICKET_VIEW, perms.CLIENT_VIEW)
        self.assertEqual(set(response.context['stats']), {'tickets_count', 'clients_count'})
        self.assertEqual(list(response.context['recent_tickets']), [ticket])

    def test_administrator_and_manager_see_the_dashboard_as_today(self):
        for role, expected in (('admin', [m for _l, m, _n in self.ELEMENTS]),
                               ('manager', [m for _l, m, n in self.ELEMENTS if perms.PORTAL_SYNC not in n])):
            self.client.force_login(CustomUser.objects.create_user(username=f's_dash_{role}', password='pass', role=role))
            html = self.client.get(reverse('dashboard')).content.decode()
            for marker in expected:
                with self.subTest(role=role, element=marker):
                    self.assertIn(marker, html)
        self.assertNotIn("fetch('/licensing/api/check-sync/')", html)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class FirstConfigurationTestCase(TestCase):
    """Installation non personnalisée : seul qui peut modifier la configuration y est envoyé."""

    def test_user_who_can_configure_is_sent_to_the_configuration(self):
        self.client.force_login(bare_user('s_first', perms.DASHBOARD_VIEW, perms.SYSTEM_CONFIG_VIEW,
                                          perms.SYSTEM_CONFIG_CHANGE))
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('system_config'))

    def test_user_who_cannot_configure_stays_on_the_dashboard(self):
        for labels in ((), (perms.SYSTEM_CONFIG_VIEW,), (perms.SYSTEM_CONFIG_CHANGE,)):
            with self.subTest(labels=labels):
                self.client.force_login(bare_user('s_first_no', perms.DASHBOARD_VIEW, *labels))
                response = self.client.get(reverse('dashboard'))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="unconfigured-notice"')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ConfigurationReadOnlyTestCase(ConfiguredMixin, TestCase):
    """Configuration : sans system.change_systemconfiguration, les champs sont en lecture seule et sans bouton."""

    SUBMIT = 'id="system-config-submit"'

    def test_reader_sees_a_read_only_form(self):
        self.client.force_login(bare_user('s_reader', perms.SYSTEM_CONFIG_VIEW))
        response = self.client.get(reverse('system_config'))
        self.assertNotContains(response, self.SUBMIT)
        form = response.context['form']
        self.assertTrue(all(field.disabled for field in form.fields.values()))

    def test_editor_sees_the_form(self):
        self.client.force_login(bare_user('s_editor', perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE))
        response = self.client.get(reverse('system_config'))
        self.assertContains(response, self.SUBMIT)
        self.assertFalse(any(field.disabled for field in response.context['form'].fields.values()))


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DashboardLayoutToolsTestCase(ConfiguredMixin, TestCase):
    """Outils « Personnaliser » des droplets : selon system.change_dashboard_layout."""

    def can_edit(self, user):
        from plugins_system.templatetags.module_hooks import module_dashboard
        request = RequestFactory().get('/')
        request.user = user
        return module_dashboard({'request': request})['can_edit']

    def test_layout_tools_follow_the_permission(self):
        self.assertTrue(self.can_edit(bare_user('s_tools', perms.DASHBOARD_LAYOUT_CHANGE)))
        self.assertFalse(self.can_edit(bare_user('s_no_tools', *[p for p in EVERYTHING
                                                                 if p != perms.DASHBOARD_LAYOUT_CHANGE])))
        admin = CustomUser.objects.create_user(username='s_tools_admin', password='pass', role='admin')
        manager = CustomUser.objects.create_user(username='s_tools_manager', password='pass', role='manager')
        self.assertTrue(self.can_edit(admin))
        self.assertFalse(self.can_edit(manager))

    def test_inactive_or_deleted_user_has_no_tools(self):
        user = bare_user('s_tools_off', perms.DASHBOARD_LAYOUT_CHANGE)
        user.is_active = False
        self.assertFalse(self.can_edit(user))
        user = bare_user('s_tools_del', perms.DASHBOARD_LAYOUT_CHANGE)
        user.is_deleted = True
        self.assertFalse(self.can_edit(user))


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class NavigationMenuTestCase(ConfiguredMixin, TestCase):
    """Menu latéral : un lien n'apparaît qu'avec les permissions que sa page exige en GET (lues sur la vue)."""

    LINKS = ('dashboard', 'maintenance_calendar', 'ticket_list', 'technician_list', 'client_list', 'lead_list',
             'building_list', 'equipment_list', 'equipment_type_list', 'ticket_type_list', 'system_config',
             'user_list', 'plugin_list', 'sync_portal')
    SECTIONS = {
        'data-section="referentiel"': ('client_list', 'lead_list', 'building_list', 'equipment_list'),
        'data-section="parametres"': ('equipment_type_list', 'ticket_type_list', 'system_config', 'user_list',
                                      'plugin_list', 'sync_portal'),
    }

    @staticmethod
    def required(name):
        view = resolve(reverse(name)).func
        return view.required_permissions_by_method.get('GET', view.required_permissions)

    @staticmethod
    def marker(name):
        return f'href="{reverse(name)}"'

    def menu(self, *labels):
        """Menu rendu sur « Mon profil », page ouverte à tout connecté."""
        self.client.force_login(bare_user('s_menu', *labels))
        response = self.client.get(reverse('my_profile'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        return html[html.index('<aside'):html.index('</aside>')]

    def test_every_link_page_declares_its_permissions(self):
        for name in self.LINKS:
            with self.subTest(link=name):
                self.assertTrue(self.required(name))

    def test_link_is_shown_with_the_permissions_of_its_page(self):
        for name in self.LINKS:
            with self.subTest(link=name):
                self.assertIn(self.marker(name), self.menu(*self.required(name)))

    def test_link_is_hidden_without_one_permission_of_its_page(self):
        for name in self.LINKS:
            for missing in self.required(name):
                with self.subTest(link=name, missing=missing):
                    menu = self.menu(*[p for p in EVERYTHING if p != missing])
                    self.assertNotIn(self.marker(name), menu)

    def test_section_is_hidden_when_none_of_its_links_is_shown(self):
        for section, names in self.SECTIONS.items():
            with self.subTest(section=section):
                self.assertNotIn(section, self.menu())
                for name in names:
                    self.assertIn(section, self.menu(*self.required(name)))
                    # Un lien à qui il manque un droit ne suffit pas à afficher sa section.
                    for missing in self.required(name):
                        if len(self.required(name)) > 1:
                            menu = self.menu(*[p for p in self.required(name) if p != missing])
                            self.assertNotIn(section, menu, f'{name} sans {missing}')

    def test_technician_portal_link_is_always_shown(self):
        self.assertIn(self.marker('technician_login'), self.menu())

    def test_default_groups_see_the_menu_as_today(self):
        admin_only = {'user_list', 'plugin_list', 'sync_portal'}
        for role in ('admin', 'manager'):
            self.client.force_login(CustomUser.objects.create_user(username=f's_menu_{role}', password='pass', role=role))
            html = self.client.get(reverse('my_profile')).content.decode()
            for name in self.LINKS:
                with self.subTest(role=role, link=name):
                    if role == 'manager' and name in admin_only:
                        self.assertNotIn(self.marker(name), html)
                    else:
                        self.assertIn(self.marker(name), html)
