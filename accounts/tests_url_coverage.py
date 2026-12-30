"""
Fichier : tests_url_coverage.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Méta-test de couverture (plan § 6.4, décision D11) : parcourt toute l'URLconf résolue et échoue si
              une vue n'a ni attribut `required_permissions` (permissions exigées, ou `()` pour « connexion
              seule »), ni place dans la liste blanche commentée des vues publiques, des vues tierces ou des vues
              à contrôle objet maison. Depuis la phase 9, il couvre toutes les routes, hors administration Django
              (permissions natives de Django) et pages des modules (hors du core, D11).
"""

from django.test import SimpleTestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, path

# Routes hors du méta-test, chacune justifiée (D11).
EXCLUDED_PREFIXES = {
    # Administration Django : is_staff, puis les permissions natives de Django par modèle (INVENTAIRE § 2.9).
    # Garde-fou : test_excluded_admin_routes_are_django_admin.
    'admin/',
    # Pages des modules montées pour les modules actifs (plugins_system/urls_loader.py) : hors du core.
    'app/',
}

# Vues publiques du core, chacune justifiée (D11). Clé : « module.nom ».
PUBLIC_VIEWS = {
    # Rapport public d'un appareil (scan du QR code, consultation d'audit F12) : conformité et échéances seulement,
    # sans propriétaire, emplacement ni interventions. Routes equipment_public_report et equipment_public_report_alt.
    'inventory.views.equipment_public_report_view',
    # QR code de ce rapport : ne révèle que l'existence d'un numéro de série (INVENTAIRE O6).
    'inventory.views.equipment_qrcode_svg_view',
    # Interface terrain : point d'entrée (aiguille vers la connexion ou le planning), connexion (n'ouvre la session
    # qu'avec has_technician_portal) et déconnexion. Tests : technician.tests_permissions.
    'technician.views.technician_root',
    'technician.views.technician_login',
    'technician.views.technician_logout',
    # API : obtention du jeton JWT (limitée par adresse IP) et vérification de la clé de licence de l'application
    # mobile à sa configuration (limitée, réponse identique pour toute clé refusée). Tests : api.tests.
    'api.views.ThrottledTokenObtainPairView',
    'api.views.MobileLicenseVerifyView',
}

# Vues de Django et des bibliothèques, liées à leur route : la même classe ailleurs ne serait pas couverte.
THIRD_PARTY_ROUTES = {
    # Racine : redirection vers le tableau de bord, qui contrôle l'accès (et aiguille l'interface terrain).
    '': 'smartops_project.urls.<lambda>',
    # Fichier pour les robots d'indexation, public par nature.
    'robots.txt': 'django.views.generic.base.TemplateView',
    # Connexion, déconnexion et mot de passe oublié de Django (connexion protégée par django-axes) : publics.
    'auth/login/': 'django.contrib.auth.views.LoginView',
    'auth/logout/': 'django.contrib.auth.views.LogoutView',
    'auth/password_reset/': 'django.contrib.auth.views.PasswordResetView',
    'auth/password_reset/done/': 'django.contrib.auth.views.PasswordResetDoneView',
    'auth/reset/<uidb64>/<token>/': 'django.contrib.auth.views.PasswordResetConfirmView',
    'auth/reset/done/': 'django.contrib.auth.views.PasswordResetCompleteView',
    # Changement de son propre mot de passe : connexion seule (login_required intégré à Django).
    'auth/password_change/': 'django.contrib.auth.views.PasswordChangeView',
    'auth/password_change/done/': 'django.contrib.auth.views.PasswordChangeDoneView',
    # Jetons JWT : rafraîchissement et révocation, publics par nature (le jeton fait foi).
    'api/v1/auth/token/refresh/': 'rest_framework_simplejwt.views.TokenRefreshView',
    'api/v1/auth/token/blacklist/': 'rest_framework_simplejwt.views.TokenBlacklistView',
    # Racine de l'API : liste des ressources, connexion seule (IsAuthenticated, permission DRF par défaut).
    'api/v1/': 'rest_framework.routers.APIRootView',
    'api/v1/<drf_format_suffix:format>': 'rest_framework.routers.APIRootView',
    # Schéma et documentation de l'API : publics (INVENTAIRE O5).
    'api/v1/schema/': 'drf_spectacular.views.SpectacularAPIView',
    'api/v1/docs/': 'drf_spectacular.views.SpectacularSwaggerView',
    'api/v1/redoc/': 'drf_spectacular.views.SpectacularRedocView',
}

# Vues dont l'accès dépend de l'objet demandé, contrôlé dans la vue et couvert par ses tests. Clé : « module.nom ».
OBJECT_CONTROLLED_VIEWS = {
    # Fichiers téléversés (D10) : photo d'intervention = maintenance.view_maintenanceticket ou intervenant terrain
    # du ticket ; autre fichier = system.view_dashboard ; refus = 404. Tests : maintenance.tests_permissions
    # (ProtectedMediaPermissionsTestCase).
    'maintenance.media.protected_media',
}


def iter_views(patterns=None, prefix=''):
    """(route, vue) pour chaque URL de l'URLconf, en descendant dans les include()."""
    for entry in get_resolver().url_patterns if patterns is None else patterns:
        if isinstance(entry, URLResolver):
            yield from iter_views(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry.callback


def view_target(view):
    """Classe de la vue (vue fondée sur une classe, vue ou ViewSet DRF), sinon la fonction elle-même."""
    return getattr(view, 'view_class', None) or getattr(view, 'cls', None) or view


def view_key(view):
    target = view_target(view)
    return f'{target.__module__}.{target.__qualname__}'


def declares_permissions(view):
    """Vue décorée (`required_permissions` sur la fonction) ou vue DRF (`required_permissions` sur la classe)."""
    return hasattr(view, 'required_permissions') or hasattr(view_target(view), 'required_permissions')


def covered_routes():
    """Toutes les routes, hors administration Django et pages des modules."""
    for route, view in iter_views():
        if not route.startswith(tuple(EXCLUDED_PREFIXES)):
            yield route, view


def hidden_by_admin_exclusion():
    """Modules des vues montées sous admin/ qui ne sont pas des vues de Django (l'exclusion les cacherait)."""
    modules = {view_target(view).__module__ for route, view in iter_views() if route.startswith('admin/')}
    return sorted(m for m in modules if not m.startswith(('django.contrib.', 'django.views.generic.')))


def allowed_without_declaration(route, view):
    key = view_key(view)
    return key in PUBLIC_VIEWS | OBJECT_CONTROLLED_VIEWS or THIRD_PARTY_ROUTES.get(route) == key


class UrlCoverageTestCase(SimpleTestCase):

    def test_every_view_declares_its_permissions(self):
        uncovered = sorted(f'{route} → {view_key(view)}' for route, view in covered_routes()
                           if not declares_permissions(view) and not allowed_without_declaration(route, view))
        self.assertEqual(uncovered, [])

    def test_the_walk_sees_the_views(self):
        """Garde-fou du méta-test lui-même : il voit bien les vues de chaque application."""
        seen = {view_key(view) for _route, view in covered_routes()}
        for key in ('accounts.views.user_list', 'accounts.views.my_profile', 'inventory.views.client_list_view',
                    'inventory.views.equipment_public_report_view', 'maintenance.views.ticket_list',
                    'maintenance.ticket_type_views.ticket_type_create', 'maintenance.media.protected_media',
                    'licensing.views.plugin_list_view', 'system.views.dashboard_view',
                    'technician.views.technician_dashboard', 'api.views.MaintenanceTicketViewSet', 'api.views.MeView',
                    'notifications.views.feed', 'notifications.views.mark_read'):
            with self.subTest(view=key):
                self.assertIn(key, seen)

    def test_excluded_admin_routes_are_django_admin(self):
        """L'exclusion de admin/ ne cache aucune vue du core."""
        self.assertTrue(any(route.startswith('admin/') for route, _view in iter_views()))
        self.assertEqual(hidden_by_admin_exclusion(), [])

    @override_settings(ROOT_URLCONF='accounts.tests_url_coverage')
    def test_admin_guard_detects_a_core_view(self):
        """Le garde-fou mord : une vue du core montée sous admin/ est signalée."""
        self.assertEqual(hidden_by_admin_exclusion(), ['system.views'])

    def test_whitelists_match_existing_views(self):
        """Une entrée de liste blanche qui ne correspond plus à aucune vue (ou à une autre route) doit être retirée."""
        seen = {view_key(view) for _route, view in iter_views()}
        self.assertEqual(sorted((PUBLIC_VIEWS | OBJECT_CONTROLLED_VIEWS) - seen), [])
        routes = {route: view_key(view) for route, view in iter_views()}
        self.assertEqual({route: routes.get(route) for route in THIRD_PARTY_ROUTES}, THIRD_PARTY_ROUTES)


def _core_view_under_admin():
    from system.views import dashboard_view
    return dashboard_view


# URLconf du test du garde-fou (test_admin_guard_detects_a_core_view) : une vue du core sous admin/.
urlpatterns = [path('admin/tableau/', _core_view_under_admin())]
