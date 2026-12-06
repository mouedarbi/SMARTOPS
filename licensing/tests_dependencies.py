"""
Tests : dépendances entre modules (SMARTOPS_REQUIRES) à l'installation et à la désinstallation,
et données des modules dans l'API des tickets.
"""

import os
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventory.models import Building, Client
from maintenance.models import MaintenanceTicket
from plugins_system.testing import FakeModuleMixin, hookimpl
from system.models import SystemConfiguration

from .installer import PluginInstaller
from .models import Plugin

REQUIRES = {'protection_incendie': ['chantiers'], 'chantiers': []}


class RequirementsReadingTests(TestCase):
    """SMARTOPS_REQUIRES est lu dans un nouveau processus, depuis le __init__.py du paquet."""

    def setUp(self):
        self.path = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.path, True)
        for name, body in (('module_avec', "SMARTOPS_REQUIRES = ['chantiers']\n"), ('module_sans', ''),
                           ('module_casse', "raise ImportError('x')\n")):
            (Path(self.path) / name).mkdir()
            (Path(self.path) / name / '__init__.py').write_text(body)
        patcher = patch.dict(os.environ, {'PYTHONPATH': self.path})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_requirements(self):
        self.assertEqual(PluginInstaller.requirements('module_avec'), ['chantiers'])
        self.assertEqual(PluginInstaller.requirements('module_sans'), [])
        self.assertIsNone(PluginInstaller.requirements('module_casse'))
        self.assertIsNone(PluginInstaller.requirements('module_absent_zzz'))


@override_settings(SECURE_SSL_REDIRECT=False)
@patch.object(PluginInstaller, 'requirements', side_effect=lambda package: REQUIRES.get(package, []))
class DependencyTests(TestCase):

    def setUp(self):
        CustomUser.objects.create_user(username='adm_dep', password='pass', role='admin')
        self.http = HttpClient()
        self.http.login(username='adm_dep', password='pass')
        SystemConfiguration.get_instance()

    def test_missing_requirements(self, _requirements):
        self.assertEqual(PluginInstaller.missing_requirements('protection_incendie'), ['chantiers'])
        Plugin.objects.create(slug='chantiers', name='Chantiers', python_path='chantiers', is_active=True)
        self.assertEqual(PluginInstaller.missing_requirements('protection_incendie'), [])

    def test_uninstall_refused_while_a_module_depends_on_it(self, _requirements):
        base = Plugin.objects.create(slug='chantiers', name='Chantiers', python_path='chantiers', is_active=True,
                                     license_key='cle')
        Plugin.objects.create(slug='protection-incendie', name='Protection incendie passive',
                              python_path='protection_incendie', is_active=True)
        with patch('licensing.views.requests.post') as release, patch('licensing.views.subprocess.Popen') as popen:
            response = self.http.get(reverse('plugin_uninstall_stream') + '?slug=chantiers')
            output = b''.join(response.streaming_content).decode()
        self.assertIn('Protection incendie passive', output)
        self.assertNotIn('SUCCÈS', output)
        release.assert_not_called()
        popen.assert_not_called()
        self.assertTrue(Plugin.objects.filter(pk=base.pk, is_active=True).exists())

    @patch('licensing.views.subprocess.run')
    @patch('licensing.views.subprocess.Popen')
    @patch('licensing.views.requests.get')
    @patch('licensing.views.LicenseService.validate_key_with_portal')
    def test_install_refused_without_required_module(self, validate, download, popen, run, _requirements):
        validate.return_value = {'success': True, 'plugin_slug': 'protection-incendie',
                                 'plugin_name': 'Protection incendie passive', 'version': '1.0.0',
                                 'package_name': 'protection_incendie', 'download_url': 'https://portal/x'}
        download.return_value = MagicMock(iter_content=lambda chunk_size: [b'x'])
        process = MagicMock(returncode=0)
        process.stdout = iter(["Successfully installed\n"])
        popen.return_value = process
        response = self.http.get(reverse('plugin_install_stream'), {'license_key': 'cle'})
        output = b''.join(response.streaming_content).decode()
        self.assertIn('chantiers', output)
        self.assertNotIn('MODULE ACTIVÉ', output)
        self.assertEqual(popen.call_count, 1)  # pip install seulement, pas de migrations
        self.assertIn('uninstall', run.call_args.args[0])
        self.assertFalse(Plugin.objects.get(slug='protection-incendie').is_active)


@override_settings(SECURE_SSL_REDIRECT=False)
class TicketApiModulesTests(FakeModuleMixin, TestCase):

    class ApiModule:
        @hookimpl
        def extend_ticket_api(self, ticket, request):
            return {'chantier': 'CH-2026-001', 'ticket': ticket.pk}

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_api_mod', password='x', role='manager')
        site = Building.objects.create(client=Client.objects.create(name='C', address='a'), name='S')
        start = timezone.now() + timedelta(days=1)
        self.ticket = MaintenanceTicket.objects.create(building=site, planned_start=start,
                                                       planned_end=start + timedelta(hours=1))
        self.api = APIClient()
        self.api.force_authenticate(self.manager)

    def test_modules_field(self):
        self.assertEqual(self.api.get(f'/api/v1/tickets/{self.ticket.pk}/').json()['modules'], {})
        self.register_module(self.ApiModule(), 'module_api_test')
        data = self.api.get(f'/api/v1/tickets/{self.ticket.pk}/').json()
        self.assertEqual(data['modules'], {'module_api_test': {'chantier': 'CH-2026-001', 'ticket': self.ticket.pk}})
