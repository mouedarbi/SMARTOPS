"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : technician
Description : Phase 7 du chantier « Permissions » : interface terrain sous maintenance.access_technician_portal ET
              statut d'intervenant terrain (is_field_worker). Protocole § 6.1 pour chaque route (anonyme, sans
              droit, droit sans le statut, droit individuel, droit via un groupe, superutilisateur, compte inactif
              ou supprimé, groupes par défaut), connexion et aiguillage, Administrateur exclu, technicien avec des
              droits supplémentaires permanents ou temporaires.
"""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser
from maintenance.tests_permissions import Data as MaintenanceData

TECH_LOGIN = '/technician/login/'
PORTAL = (perms.TECHNICIAN_PORTAL_ACCESS,)
EVERYTHING = tuple(sorted(set().union(*perms.DEFAULT_GROUP_PERMISSIONS.values())))


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


counter = iter(range(1, 10 ** 6))


def account(prefix, *labels, field_worker=True):
    """Compte sans aucun groupe, avec les permissions individuelles données ; intervenant terrain par défaut."""
    user = CustomUser.objects.create_user(username=f'{prefix}_{next(counter)}', password='pass', role='manager',
                                          is_field_worker=field_worker)
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in set(labels)])
    return CustomUser.objects.get(pk=user.pk)


def own_ticket(user):
    return MaintenanceData.ticket(technician=user.technician_profile) if user.is_field_worker else MaintenanceData.planned()


# (libellé, méthode, fabrique d'URL selon le compte, données du POST, statut si autorisé)
ROUTES = [
    ('technician_dashboard', 'get', lambda user: reverse('technician_dashboard'), None, 200),
    ('technician_history', 'get', lambda user: reverse('technician_history'), None, 200),
    ('technician_profile', 'get', lambda user: reverse('technician_profile'), None, 200),
    ('technician_profile', 'post', lambda user: reverse('technician_profile'), {'language': 'fr'}, 302),
    ('technician_ticket_detail', 'get', lambda user: reverse('technician_ticket_detail', args=[own_ticket(user).pk]),
     None, 200),
    ('start_intervention', 'post', lambda user: reverse('start_intervention', args=[own_ticket(user).pk]), {}, 302),
    ('stop_intervention', 'get', lambda user: reverse('stop_intervention', args=[own_ticket(user).pk]), None, 302),
    ('pause_intervention', 'post', lambda user: reverse('pause_intervention', args=[own_ticket(user).pk]), {}, 302),
]
PORTAL_VIEWS = sorted({name for name, *_rest in ROUTES})


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TechnicianPortalAccessTestCase(TestCase):
    """§ 6.1 pour chaque route de l'interface terrain."""

    def call(self, method, url, data, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(url) if method == 'get' else self.client.post(url, data or {})

    def assertAllowed(self, label, method, user, data, expected):
        response = self.call(method, ROUTE_URL[label, method](user), data, user)
        self.assertEqual(response.status_code, expected, f'{label} {method.upper()}')
        if expected == 302:
            self.assertFalse(response.url.startswith(TECH_LOGIN), response.url)

    def assertRefused(self, label, method, user, data):
        response = self.call(method, ROUTE_URL[label, method](user), data, user)
        self.assertEqual(response.status_code, 403, f'{label} {method.upper()}')

    def test_anonymous_is_sent_to_the_technician_login(self):
        user = account('t_anon', *PORTAL)
        for label, method, make_url, data, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                url = make_url(user)
                response = self.call(method, url, data)
                self.assertEqual(response.status_code, 302)
                parts = urlsplit(response.url)
                self.assertEqual(parts.path, TECH_LOGIN)
                self.assertEqual(parse_qs(parts.query)['next'], [url])

    def test_field_worker_without_the_permission_gets_403(self):
        user = account('t_none', *[p for p in EVERYTHING if p != perms.TECHNICIAN_PORTAL_ACCESS])
        for label, method, _make_url, data, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                self.assertRefused(label, method, user, data)

    def test_permission_without_field_worker_status_gets_403(self):
        user = account('t_not_field', *EVERYTHING, field_worker=False)
        for label, method, _make_url, data, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                self.assertRefused(label, method, user, data)

    def test_individual_permission(self):
        for label, method, _make_url, data, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                self.assertAllowed(label, method, account('t_ind', *PORTAL), data, expected)

    def test_permission_through_a_group(self):
        group = Group.objects.create(name='Terrain sur mesure')
        group.permissions.add(permission(perms.TECHNICIAN_PORTAL_ACCESS))
        for label, method, _make_url, data, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                user = account('t_grp')
                user.groups.add(group)
                self.assertAllowed(label, method, CustomUser.objects.get(pk=user.pk), data, expected)

    def test_temporary_permission(self):
        root = CustomUser.objects.create_superuser(username='t_tmp_root', email='root@example.com', password='pass')
        for label, method, _make_url, data, expected in ROUTES:
            with self.subTest(route=f'{label} {method}'):
                user = account('t_tmp')
                rights.grant_temporary(root, user, permission=permission(perms.TECHNICIAN_PORTAL_ACCESS),
                                       ends_at=timezone.now() + timedelta(days=1), reason='Renfort')
                self.assertAllowed(label, method, CustomUser.objects.get(pk=user.pk), data, expected)

    def test_superuser_only_as_field_worker(self):
        root = CustomUser.objects.create_superuser(username='t_root', email='root@example.com', password='pass')
        self.assertFalse(root.is_field_worker)
        field_root = CustomUser.objects.create_superuser(username='t_root_field', email='rf@example.com',
                                                         password='pass', is_field_worker=True)
        for label, method, _make_url, data, expected in ROUTES:
            with self.subTest(route=f'{label} {method}', superuser='simple'):
                self.assertRefused(label, method, root, data)
            with self.subTest(route=f'{label} {method}', superuser='intervenant terrain'):
                self.assertAllowed(label, method, field_root, data, expected)

    def test_inactive_or_deleted_user_is_refused(self):
        for label, method, make_url, data, _expected in ROUTES:
            with self.subTest(route=f'{label} {method}', account='inactif'):
                user = account('t_off', *PORTAL)
                url = make_url(user)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                response = self.call(method, url, data, user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{TECH_LOGIN}?next='))
            with self.subTest(route=f'{label} {method}', account='supprimé'):
                user = account('t_del', *PORTAL)
                url = make_url(user)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(method, url, data, user).status_code, 403)

    def test_default_groups(self):
        """Technicien : son interface. Gestionnaire et Administrateur (sans le statut) : 403."""
        technician = CustomUser.objects.create_user(username='t_def_tech', password='pass', role='technician')
        others = [CustomUser.objects.create_user(username=f't_def_{role}', password='pass', role=role)
                  for role in ('manager', 'admin')]
        self.assertTrue(others[1].has_perm(perms.TECHNICIAN_PORTAL_ACCESS))
        for label, method, _make_url, data, expected in ROUTES:
            with self.subTest(route=f'{label} {method}', role='technician'):
                self.assertAllowed(label, method, technician, data, expected)
            for user in others:
                with self.subTest(route=f'{label} {method}', role=user.role):
                    self.assertRefused(label, method, user, data)

    def test_portal_views_declare_their_rule(self):
        for name in PORTAL_VIEWS:
            with self.subTest(view=name):
                view = resolve(ROUTE_URL[name, 'get' if (name, 'get') in ROUTE_URL else 'post'](
                    account('t_decl', *PORTAL))).func
                self.assertEqual(view.required_permissions, PORTAL)
                self.assertTrue(view.requires_field_worker)


ROUTE_URL = {(label, method): make_url for label, method, make_url, _data, _expected in ROUTES}


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TechnicianLoginAndRoutingTestCase(TestCase):
    """Connexion terrain et aiguillage : seul un intervenant terrain avec le droit entre dans l'interface."""

    def login_post(self, user):
        self.client.logout()
        return self.client.post(reverse('technician_login'), {'username': user.username, 'password': 'pass'})

    def test_field_worker_with_the_permission_logs_in(self):
        response = self.login_post(account('t_log', *PORTAL))
        self.assertRedirects(response, reverse('technician_dashboard'), fetch_redirect_response=False)

    def test_others_cannot_log_in_to_the_portal(self):
        admin = CustomUser.objects.create_user(username='t_log_admin', password='pass', role='admin')
        for user in (admin, account('t_log_none', *[p for p in EVERYTHING if p != perms.TECHNICIAN_PORTAL_ACCESS]),
                     account('t_log_not_field', *PORTAL, field_worker=False)):
            with self.subTest(user=user.username):
                response = self.login_post(user)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Accès réservé au personnel technique.')
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_root_and_login_page_route_by_the_rule(self):
        technician = CustomUser.objects.create_user(username='t_route_tech', password='pass', role='technician')
        admin = CustomUser.objects.create_user(username='t_route_admin', password='pass', role='admin')
        cases = ((technician, 'technician_dashboard'), (admin, None))
        for user, portal_target in cases:
            with self.subTest(user=user.role):
                self.client.force_login(user)
                root = self.client.get(reverse('technician_root'))
                login_page = self.client.get(reverse('technician_login'))
                if portal_target:
                    self.assertRedirects(root, reverse(portal_target), fetch_redirect_response=False)
                    self.assertRedirects(login_page, reverse(portal_target), fetch_redirect_response=False)
                else:
                    self.assertRedirects(root, reverse('technician_login'), fetch_redirect_response=False)
                    self.assertRedirects(login_page, reverse('dashboard'), fetch_redirect_response=False)

    def test_administrator_is_never_routed_to_the_portal(self):
        admin = CustomUser.objects.create_user(username='t_route_admin2', password='pass', role='admin')
        self.client.force_login(admin)
        for name in ('dashboard', 'my_profile'):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertNotEqual(response.get('Location', ''), reverse('technician_dashboard'))
                self.assertNotEqual(response.get('Location', ''), reverse('technician_profile'))
        self.assertFalse(perms.uses_technician_portal(admin))
        self.assertFalse(perms.has_technician_portal(admin))

    def test_portal_without_field_worker_status_is_not_routed(self):
        user = account('t_route_nf', *PORTAL, field_worker=False)
        self.assertFalse(perms.uses_technician_portal(user))
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)

    def test_technician_is_routed_from_the_management(self):
        technician = CustomUser.objects.create_user(username='t_route_tech2', password='pass', role='technician')
        self.client.force_login(technician)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('technician_dashboard'),
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('my_profile')), reverse('technician_profile'),
                             fetch_redirect_response=False)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TechnicianWithMoreRightsTestCase(TestCase):
    """Un technicien qui reçoit des droits supplémentaires garde son interface et ouvre en plus leurs écrans."""

    EXTRA = (perms.DASHBOARD_VIEW, perms.TICKET_VIEW)
    MENU_LINK = f'href="/system/dashboard/"'

    def setUp(self):
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Ma Société'
        config.save()
        self.technician = CustomUser.objects.create_user(username='t_more', password='pass', role='technician')

    def check(self, user):
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('technician_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('ticket_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('client_list')).status_code, 403)
        self.assertContains(self.client.get(reverse('technician_dashboard')), self.MENU_LINK)
        self.assertRedirects(self.login(user), reverse('technician_dashboard'), fetch_redirect_response=False)

    def login(self, user):
        self.client.logout()
        return self.client.post(reverse('technician_login'), {'username': user.username, 'password': 'pass'})

    def test_permanent_rights(self):
        self.technician.user_permissions.add(*[permission(p) for p in self.EXTRA])
        self.check(CustomUser.objects.get(pk=self.technician.pk))

    def test_temporary_rights(self):
        root = CustomUser.objects.create_superuser(username='t_more_root', email='root@example.com', password='pass')
        for label in self.EXTRA:
            rights.grant_temporary(root, self.technician, permission=permission(label),
                                   ends_at=timezone.now() + timedelta(days=1), reason='Remplacement')
        self.check(CustomUser.objects.get(pk=self.technician.pk))

    def test_plain_technician_has_no_management_link(self):
        self.client.force_login(self.technician)
        self.assertNotContains(self.client.get(reverse('technician_dashboard')), self.MENU_LINK)
