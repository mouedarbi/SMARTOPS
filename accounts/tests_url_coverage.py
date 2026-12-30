"""
Fichier : tests_url_coverage.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Méta-test de couverture (plan § 6.4, décision D11) : parcourt toute l'URLconf résolue et échoue si
              une vue d'une application convertie n'a ni attribut `required_permissions` (permissions exigées,
              ou `()` pour « connexion seule »), ni place dans la liste blanche commentée des vues publiques
              ou des vues à contrôle objet maison.
              CONVERTED_APPS s'allonge à chaque phase du chantier ; à la phase 9, il contient toutes les
              applications du core et le méta-test couvre tout.
"""

from django.test import SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver

# Applications dont les vues sont passées sous permissions (une par phase).
CONVERTED_APPS = ('accounts', 'inventory', 'maintenance', 'licensing', 'system', 'technician', 'api')

# Vues publiques des applications converties, chacune justifiée (D11). Clé : « module.nom ».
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


def in_converted_app(view):
    module = view_target(view).__module__
    return any(module == app or module.startswith(f'{app}.') for app in CONVERTED_APPS)


class UrlCoverageTestCase(SimpleTestCase):

    def test_every_view_of_converted_apps_declares_its_permissions(self):
        uncovered = sorted(f'{route} → {view_key(view)}' for route, view in iter_views()
                           if in_converted_app(view) and not declares_permissions(view)
                           and view_key(view) not in PUBLIC_VIEWS | OBJECT_CONTROLLED_VIEWS)
        self.assertEqual(uncovered, [])

    def test_the_walk_sees_the_converted_views(self):
        """Garde-fou du méta-test lui-même : il voit bien les vues des applications converties."""
        seen = {view_key(view) for _route, view in iter_views() if in_converted_app(view)}
        self.assertIn('accounts.views.user_list', seen)
        self.assertIn('accounts.views.my_profile', seen)
        self.assertIn('inventory.views.client_list_view', seen)
        self.assertIn('inventory.views.equipment_public_report_view', seen)
        self.assertIn('maintenance.views.ticket_list', seen)
        self.assertIn('maintenance.ticket_type_views.ticket_type_create', seen)
        self.assertIn('maintenance.media.protected_media', seen)
        self.assertIn('licensing.views.plugin_list_view', seen)
        self.assertIn('system.views.dashboard_view', seen)
        self.assertIn('technician.views.technician_dashboard', seen)
        self.assertIn('api.views.MaintenanceTicketViewSet', seen)
        self.assertIn('api.views.MeView', seen)

    def test_public_views_exist(self):
        """Une entrée de la liste blanche qui ne correspond plus à aucune vue doit être retirée."""
        seen = {view_key(view) for _route, view in iter_views()}
        self.assertEqual(sorted((PUBLIC_VIEWS | OBJECT_CONTROLLED_VIEWS) - seen), [])
