"""
Fichier : tests.py
Projet : SMARTOPS (Core Application)
Application : licensing
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Tests unitaires du module de licensing, validation de plugins et communication mockée.
"""

from unittest.mock import patch, MagicMock
from django.test import TestCase, Client as HttpClient, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model

from licensing.models import Plugin
from licensing.services import LicenseService
from system.models import SystemConfiguration

User = get_user_model()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class LicensingUnitTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='admin_lic',
            password='password123',
            role='admin'
        )
        self.client_http = HttpClient()
        self.client_http.login(username='admin_lic', password='password123')
        self.sys_config = SystemConfiguration.get_instance()

    def test_plugin_model_creation_and_hash(self):
        """Vérifie la création d'un modèle Plugin et la fonction statique de hachage de clé."""
        plugin = Plugin.objects.create(
            slug='smartops-analytics',
            python_path='smartops_analytics',
            name='Module Analytics',
            version='1.0.0',
            license_key='1234-5678-90ab-cdef',
            is_active=True
        )
        self.assertEqual(plugin.slug, 'smartops-analytics')
        self.assertTrue(plugin.is_active)
        self.assertIn('Module Analytics', str(plugin))

        # Test de hachage SHA-256
        hashed = Plugin.hash_key('1234-5678-90ab-cdef')
        self.assertIsInstance(hashed, str)
        self.assertEqual(len(hashed), 64)

    @patch('requests.post')
    def test_license_service_validate_key_success(self, mock_post):
        """Vérifie la validation réussie d'une clé auprès du portail mocké."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "success": True,
            "plugin_slug": "smartops-iot",
            "plugin_name": "Connecteur IoT",
            "version": "1.2.0",
            "download_url": "https://www.opensmartops.org/download/test/"
        }
        mock_post.return_value = mock_response

        result = LicenseService.validate_key_with_portal("valid-license-key-uuid")
        self.assertTrue(result.get("success"))
        self.assertEqual(result.get("plugin_slug"), "smartops-iot")
        self.assertEqual(result.get("version"), "1.2.0")

    @patch('requests.post')
    def test_license_service_validate_key_forbidden_quota(self, mock_post):
        """Vérifie le rejet d'une clé lorsque le quota est dépassé ou la clé invalide."""
        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_post.return_value = mock_response

        result = LicenseService.validate_key_with_portal("exceeded-quota-uuid")
        self.assertFalse(result.get("success"))
        self.assertIn("déjà activée", result.get("error"))

    @patch('requests.post')
    def test_license_service_shows_portal_error_message(self, mock_post):
        """Le message d'erreur renvoyé par le portail est transmis tel quel."""
        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_response.json.return_value = {
            "success": False,
            "error": "Ce module est déjà activé sur cette installation avec une autre licence."
        }
        mock_post.return_value = mock_response

        result = LicenseService.validate_key_with_portal("second-license-uuid")
        self.assertFalse(result.get("success"))
        self.assertEqual(result.get("error"), mock_response.json.return_value["error"])

    @staticmethod
    def portal_response(status_code, payload=None):
        response = MagicMock()
        response.status_code = status_code
        response.json.return_value = payload or {}
        return response

    @patch('requests.post')
    def test_sync_registers_the_installation_then_sends_its_secret(self, mock_post):
        """Premier contact : enregistrement, secret conservé puis présenté en Bearer à la synchronisation."""
        mock_post.side_effect = [
            self.portal_response(201, {"success": True, "installation_secret": "secret-recu"}),
            self.portal_response(200, {"success": True, "updates_available": False, "module_updates": []}),
        ]
        result = LicenseService.sync_with_portal()
        self.assertTrue(result.get("success"))
        self.assertTrue(mock_post.call_args_list[0].args[0].endswith('/api/licensing/register/'))
        self.assertEqual(mock_post.call_args_list[1].kwargs['headers'], {"Authorization": "Bearer secret-recu"})
        self.sys_config.refresh_from_db()
        self.assertEqual(self.sys_config.installation_secret, "secret-recu")

    @patch('requests.post')
    def test_sync_reuses_the_stored_secret(self, mock_post):
        self.sys_config.installation_secret = "secret-existant"
        self.sys_config.save()
        mock_post.return_value = self.portal_response(200, {"success": True, "module_updates": []})
        LicenseService.sync_with_portal()
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(mock_post.call_args.kwargs['headers'], {"Authorization": "Bearer secret-existant"})

    @patch('requests.post')
    def test_sync_reports_registration_refused(self, mock_post):
        """Installation déjà enregistrée sur le Portail sans secret local : erreur claire, pas de synchronisation."""
        mock_post.return_value = self.portal_response(409, {"success": False})
        result = LicenseService.sync_with_portal()
        self.assertFalse(result.get("success"))
        self.assertIn("déjà enregistrée", result.get("error"))
        self.assertEqual(mock_post.call_count, 1)
        self.sys_config.refresh_from_db()
        self.assertEqual(self.sys_config.installation_secret, "")

    @patch('requests.post')
    def test_sync_reports_unrecognised_installation_and_rate_limit(self, mock_post):
        self.sys_config.installation_secret = "secret-perime"
        self.sys_config.save()
        mock_post.return_value = self.portal_response(401)
        self.assertIn("non reconnue", LicenseService.sync_with_portal().get("error"))
        mock_post.return_value = self.portal_response(429)
        self.assertIn("Trop de synchronisations", LicenseService.sync_with_portal().get("error"))

    @patch('licensing.views.requests.get')
    @patch('licensing.views.LicenseService.validate_key_with_portal')
    def test_install_stream_refuses_an_already_active_module(self, mock_validate, mock_get):
        """Une autre clé ne remplace pas la licence d'un module déjà actif."""
        Plugin.objects.create(
            slug='smartops-iot', python_path='smartops_iot', name='Connecteur IoT',
            version='1.2.0', license_key='first-license-uuid', is_active=True
        )
        mock_validate.return_value = {
            "success": True,
            "plugin_slug": "smartops-iot",
            "plugin_name": "Connecteur IoT",
            "version": "1.2.0",
            "download_url": "https://www.opensmartops.org/download/test/"
        }

        response = self.client_http.get(reverse('plugin_install_stream'), {'license_key': 'second-license-uuid'})
        content = b''.join(response.streaming_content).decode()

        self.assertIn("déjà installé et actif", content)
        mock_get.assert_not_called()
        plugin = Plugin.objects.get(slug='smartops-iot')
        self.assertEqual(plugin.license_key, 'first-license-uuid')
        self.assertTrue(plugin.is_active)

    def test_plugin_list_view_get(self):
        """Vérifie l'affichage de la page de gestion des plugins."""
        url = reverse('plugin_list')
        response = self.client_http.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modules Premium")

    def test_plugin_menus_hidden_when_no_active_plugin(self):
        """Sans module actif en base, aucune entrée de menu de plugin n'est injectée."""
        from plugins_system.context_processors import plugin_menus
        from django.test import RequestFactory

        Plugin.objects.all().delete()
        ctx = plugin_menus(RequestFactory().get('/'))
        self.assertEqual(ctx['plugin_menus'], [])

        # La section « Extensions » ne doit pas apparaître dans la sidebar
        response = self.client_http.get(reverse('plugin_list'))
        self.assertNotContains(response, '>Extensions<')

    def test_hot_reload_sends_sighup_under_gunicorn(self):
        """_hot_reload envoie SIGHUP au process maître lorsqu'on tourne sous gunicorn."""
        from licensing.views import _hot_reload
        from django.test import RequestFactory

        request = RequestFactory().get('/')
        request.META['SERVER_SOFTWARE'] = 'gunicorn/26.0.0'
        # signal.SIGHUP n'existe pas sous Windows : on le simule (valeur POSIX 1) pour un test portable.
        with patch('licensing.views.os.kill') as mock_kill, \
             patch('licensing.views.os.getppid', return_value=4242), \
             patch('licensing.views.signal.SIGHUP', 1, create=True):
            lines = _hot_reload(request)
            mock_kill.assert_called_once()
            args = mock_kill.call_args[0]
            self.assertEqual(args[0], 4242)
        self.assertTrue(any('à chaud' in line for line in lines))

    def test_hot_reload_noop_without_gunicorn(self):
        """Hors gunicorn (runserver), _hot_reload n'envoie aucun signal."""
        from licensing.views import _hot_reload
        from django.test import RequestFactory

        request = RequestFactory().get('/')
        request.META['SERVER_SOFTWARE'] = 'WSGIServer/0.2 CPython/3.13'
        with patch('licensing.views.os.kill') as mock_kill:
            _hot_reload(request)
            mock_kill.assert_not_called()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class PluginAdminAccessTestCase(TestCase):
    """La gestion des modules premium est réservée à l'administrateur (CDC F10)."""

    URL_NAMES = ('plugin_list', 'plugin_install_stream', 'plugin_uninstall_stream', 'sync_portal', 'api_check_sync')

    def setUp(self):
        config = SystemConfiguration.get_instance()
        config.company_name = 'Ma Société'
        config.save()
        for username, role in (('adm', 'admin'), ('mgr', 'manager'), ('tech', 'technician')):
            User.objects.create_user(username=username, password='pass', role=role)

    def client_for(self, username):
        client = HttpClient()
        client.login(username=username, password='pass')
        return client

    def test_manager_and_technician_are_refused(self):
        for username in ('mgr', 'tech'):
            client = self.client_for(username)
            for name in self.URL_NAMES:
                response = client.get(reverse(name))
                self.assertEqual(response.status_code, 302, f'{username} {name}')
                self.assertIn(reverse('login'), response.url)
            response = client.post(reverse('plugin_list'), {'license_key': 'ABC'})
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse('login'), response.url)

    @patch('licensing.views.LicenseService.activate_plugin')
    def test_manager_cannot_activate_a_license(self, mock_activate):
        self.client_for('mgr').post(reverse('plugin_list'), {'license_key': 'ABC'})
        mock_activate.assert_not_called()

    def test_admin_is_allowed(self):
        response = self.client_for('adm').get(reverse('plugin_list'))
        self.assertEqual(response.status_code, 200)

    def test_admin_links_hidden_from_manager(self):
        response = self.client_for('mgr').get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        for name in ('plugin_list', 'sync_portal', 'api_check_sync'):
            self.assertNotContains(response, reverse(name))
        response = self.client_for('adm').get(reverse('dashboard'))
        for name in ('plugin_list', 'sync_portal', 'api_check_sync'):
            self.assertContains(response, reverse(name))
