"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Socle des permissions Django (chantier « Permissions », phase 1) : constantes de
              accounts/permissions.py, permissions métier déclarées dans les modèles, décorateurs
              require_permission / login_only, aiguillage vers l'interface technicien, page 403.
              Ce module sert aussi d'URLconf de test : les routes du Core plus quelques vues factices.
"""

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import path

from accounts import permissions as perms
from accounts.models import CustomUser
from smartops_project.urls import urlpatterns as core_urlpatterns


@perms.require_permission(perms.CLIENT_VIEW)
def single_view(request):
    return HttpResponse('ok')


@perms.require_permission(perms.CLIENT_VIEW, perms.BUILDING_VIEW)
def two_perms_view(request):
    return HttpResponse('ok')


@perms.require_permission(GET=(perms.EQUIPMENT_TYPE_VIEW,), POST=(perms.EQUIPMENT_TYPE_ADD,))
def by_method_view(request):
    return HttpResponse('ok')


@perms.require_permission(perms.TECHNICIAN_PORTAL_ACCESS, login_url='technician_login')
def portal_view(request):
    return HttpResponse('ok')


@perms.login_only
def self_service_view(request):
    return HttpResponse('ok')


urlpatterns = core_urlpatterns + [
    path('__tests__/single/', single_view),
    path('__tests__/two/', two_perms_view),
    path('__tests__/by-method/', by_method_view),
    path('__tests__/portal/', portal_view),
    path('__tests__/self/', self_service_view),
]


def split(permission):
    app_label, codename = permission.split('.')
    return app_label, codename


class PermissionConstantsTestCase(TestCase):

    def test_every_constant_names_an_existing_permission(self):
        """Une constante qui ne correspond à aucune permission en base protégerait une vue avec un droit introuvable."""
        self.assertTrue(perms.all_permissions())
        for permission in perms.all_permissions():
            with self.subTest(permission=permission):
                app_label, codename = split(permission)
                self.assertTrue(
                    Permission.objects.filter(content_type__app_label=app_label, codename=codename).exists())

    def test_business_permissions_are_declared_on_their_model(self):
        for permission, model_label in perms.BUSINESS_PERMISSIONS:
            with self.subTest(permission=permission):
                app_label, codename = split(permission)
                model = apps.get_model(model_label)
                self.assertIn(codename, [code for code, _name in model._meta.permissions])
                self.assertTrue(Permission.objects.filter(
                    content_type=ContentType.objects.get_for_model(model), codename=codename).exists())

    def test_business_permissions_are_listed_once(self):
        listed = [permission for permission, _model in perms.BUSINESS_PERMISSIONS]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(len(listed), 11)


def grant(user, *permissions):
    """Donne à `user` des permissions individuelles (« app_label.codename »)."""
    for permission in permissions:
        app_label, codename = split(permission)
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))


def assert_has_no_permission(testcase, user, *tested):
    """
    Précondition, vérifiée juste avant l'action testée : l'utilisateur, relu en base, n'a aucune permission.
    Prouve que la synchronisation rôle → groupe (P1) ne l'a pas remis dans son groupe entre-temps.
    """
    testcase.assertTrue(tested)
    fresh = CustomUser.objects.get(pk=user.pk)
    testcase.assertEqual(fresh.get_all_permissions(), set())
    for permission in tested:
        testcase.assertFalse(fresh.has_perm(permission), permission)


@override_settings(ROOT_URLCONF='accounts.tests_permissions', SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class RequirePermissionTestCase(TestCase):
    """Protocole § 6.1 du chantier, sur des vues factices protégées par le décorateur."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='perm_user', password='x', role='technician')

    def login(self, user=None):
        self.client.force_login(user or self.user)

    def test_anonymous_is_redirected_to_login_with_next(self):
        response = self.client.get('/__tests__/single/?a=1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/auth/login/?next=/__tests__/single/%3Fa%3D1')

    def test_anonymous_portal_view_goes_to_technician_login(self):
        response = self.client.get('/__tests__/portal/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/technician/login/?next=/__tests__/portal/')

    def test_authenticated_without_permission_gets_403(self):
        self.user.groups.clear()
        self.login()
        for url, view in (('/__tests__/single/', single_view), ('/__tests__/two/', two_perms_view),
                          ('/__tests__/portal/', portal_view)):
            with self.subTest(url=url):
                assert_has_no_permission(self, self.user, *view.required_permissions)
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_individual_permission_is_enough(self):
        grant(self.user, perms.CLIENT_VIEW)
        self.login()
        self.assertEqual(self.client.get('/__tests__/single/').status_code, 200)

    def test_permission_through_group(self):
        group = Group.objects.create(name='Groupe de test')
        app_label, codename = split(perms.CLIENT_VIEW)
        group.permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        self.user.groups.add(group)
        self.login()
        self.assertEqual(self.client.get('/__tests__/single/').status_code, 200)

    def test_superuser_is_allowed(self):
        root = CustomUser.objects.create_superuser(username='perm_root', password='x', email='r@x.be', role='admin')
        self.login(root)
        for url in ('/__tests__/single/', '/__tests__/two/', '/__tests__/by-method/', '/__tests__/portal/'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_inactive_user_with_permission_is_refused(self):
        grant(self.user, perms.CLIENT_VIEW)
        self.user.is_active = False
        self.user.save()
        self.login()  # la session d'un compte désactivé n'authentifie plus : retour à la connexion
        response = self.client.get('/__tests__/single/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/auth/login/'))

    def test_soft_deleted_user_with_permission_is_refused(self):
        grant(self.user, perms.CLIENT_VIEW)
        self.user.soft_delete()
        self.login()
        response = self.client.get('/__tests__/single/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/auth/login/'))

    def test_deleted_flag_alone_is_refused(self):
        """Garde-fou : un compte marqué supprimé mais resté actif (donnée incohérente) n'a aucun droit."""
        grant(self.user, perms.CLIENT_VIEW)
        CustomUser.objects.filter(pk=self.user.pk).update(is_deleted=True, deleted_at='2026-01-01T00:00:00Z')
        self.login()
        self.assertEqual(self.client.get('/__tests__/single/').status_code, 403)

    def test_every_listed_permission_is_required(self):
        grant(self.user, perms.CLIENT_VIEW)
        self.login()
        self.assertEqual(self.client.get('/__tests__/two/').status_code, 403)
        grant(self.user, perms.BUILDING_VIEW)
        self.user = CustomUser.objects.get(pk=self.user.pk)
        self.assertEqual(self.client.get('/__tests__/two/').status_code, 200)

    def test_permission_by_method(self):
        grant(self.user, perms.EQUIPMENT_TYPE_VIEW)
        self.login()
        self.assertEqual(self.client.get('/__tests__/by-method/').status_code, 200)
        self.assertEqual(self.client.head('/__tests__/by-method/').status_code, 200)
        self.assertEqual(self.client.post('/__tests__/by-method/').status_code, 403)
        grant(self.user, perms.EQUIPMENT_TYPE_ADD)
        self.assertEqual(self.client.post('/__tests__/by-method/').status_code, 200)

    def test_unlisted_method_requires_every_listed_permission(self):
        """Une méthode non prévue (PUT, DELETE…) exige toutes les permissions citées : jamais d'accès par défaut."""
        grant(self.user, perms.EQUIPMENT_TYPE_VIEW)
        self.login()
        self.assertEqual(self.client.put('/__tests__/by-method/').status_code, 403)
        self.assertEqual(self.client.delete('/__tests__/by-method/').status_code, 403)
        grant(self.user, perms.EQUIPMENT_TYPE_ADD)
        self.assertEqual(self.client.put('/__tests__/by-method/').status_code, 200)

    def test_required_permissions_attribute(self):
        self.assertEqual(single_view.required_permissions, (perms.CLIENT_VIEW,))
        self.assertEqual(two_perms_view.required_permissions, tuple(sorted((perms.CLIENT_VIEW, perms.BUILDING_VIEW))))
        self.assertEqual(by_method_view.required_permissions,
                         tuple(sorted((perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD))))
        self.assertEqual(self_service_view.required_permissions, ())

    def test_misconfiguration_is_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            perms.require_permission()
        with self.assertRaises(ImproperlyConfigured):
            perms.require_permission('view_client')  # sans app_label
        with self.assertRaises(ImproperlyConfigured):
            perms.require_permission(TRACE=(perms.CLIENT_VIEW,))  # méthode inconnue


@override_settings(ROOT_URLCONF='accounts.tests_permissions', SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LoginOnlyTestCase(TestCase):

    def test_anonymous_is_redirected(self):
        response = self.client.get('/__tests__/self/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/auth/login/?next=/__tests__/self/')

    def test_any_authenticated_user_is_allowed(self):
        self.client.force_login(CustomUser.objects.create_user(username='self_user', password='x', role='technician'))
        self.assertEqual(self.client.get('/__tests__/self/').status_code, 200)

    def test_deleted_flag_alone_is_refused(self):
        user = CustomUser.objects.create_user(username='self_deleted', password='x', role='technician')
        CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at='2026-01-01T00:00:00Z')
        self.client.force_login(user)
        self.assertEqual(self.client.get('/__tests__/self/').status_code, 403)


class TechnicianPortalRoutingTestCase(TestCase):
    """Aiguillage D1 : portail technicien sans tableau de bord → interface technicien."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='routing_user', password='x', role='technician')

    def fresh(self):
        return CustomUser.objects.get(pk=self.user.pk)

    def test_without_any_permission(self):
        self.user.groups.clear()
        user = self.fresh()
        assert_has_no_permission(self, user, perms.TECHNICIAN_PORTAL_ACCESS, perms.DASHBOARD_VIEW)
        self.assertFalse(perms.uses_technician_portal(user))

    def test_portal_without_dashboard(self):
        grant(self.user, perms.TECHNICIAN_PORTAL_ACCESS)
        self.assertTrue(perms.uses_technician_portal(self.fresh()))

    def test_portal_with_dashboard(self):
        grant(self.user, perms.TECHNICIAN_PORTAL_ACCESS, perms.DASHBOARD_VIEW)
        self.assertFalse(perms.uses_technician_portal(self.fresh()))

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='routing_root', password='x', email='r@x.be', role='admin')
        self.assertFalse(perms.uses_technician_portal(root))


@override_settings(ROOT_URLCONF='accounts.tests_permissions', SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ForbiddenPageTestCase(TestCase):

    def test_403_page(self):
        user = CustomUser.objects.create_user(username='forbidden_user', password='x', role='manager')
        user.groups.clear()
        self.client.force_login(user)  # enregistre last_login : un save() a lieu ici
        assert_has_no_permission(self, user, *single_view.required_permissions)
        response = self.client.get('/__tests__/single/')
        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, '403.html')
        self.assertContains(response, 'Accès refusé', status_code=403)
        self.assertContains(response, 'role="alert"', status_code=403)
        self.assertContains(response, 'href="/"', status_code=403)
