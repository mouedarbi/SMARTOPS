"""
Tests des hooks des modules : socle (modules actifs, erreurs isolées), blocs de fiche, champs de formulaire.
"""

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django import forms
from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.models import MaintenanceTicket

from .hooks import call_hook, collect
from .testing import FakeModuleMixin, hookimpl

TEMPLATE_DIR = tempfile.mkdtemp()
(Path(TEMPLATE_DIR) / 'fake_module').mkdir()
(Path(TEMPLATE_DIR) / 'fake_module' / '_panel.html').write_text('<p class="fake-panel">{{ label }} : {{ obj }}</p>')
TEMPLATES = [{**settings.TEMPLATES[0], 'DIRS': [*settings.TEMPLATES[0]['DIRS'], TEMPLATE_DIR]}]


class PanelModule:
    """Faux module : un bloc sur chaque fiche, un champ « Référence externe » sur chaque formulaire."""

    def __init__(self):
        self.saved = []

    @hookimpl
    def register_detail_panels(self, target, obj, request):
        return [{'title': f'Bloc {target}', 'icon': 'la-star', 'template': 'fake_module/_panel.html',
                 'context': {'label': f'module-{target}'}}]

    @hookimpl
    def extend_form(self, form_name, form):
        form.fields['fake_reference'] = forms.CharField(label='Référence externe', required=False)

    @hookimpl
    def form_saved(self, form_name, form, instance):
        self.saved.append((form_name, instance.pk, form.cleaned_data.get('fake_reference')))


class BrokenModule:
    @hookimpl
    def register_detail_panels(self, target, obj, request):
        raise RuntimeError("module cassé")

    @hookimpl
    def extend_form(self, form_name, form):
        raise RuntimeError("module cassé")


@override_settings(SECURE_SSL_REDIRECT=False, TEMPLATES=TEMPLATES,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ModuleHooksTestCase(FakeModuleMixin, TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMPLATE_DIR, ignore_errors=True)

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_hooks', password='x', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_hooks', password='x', role='technician').technician_profile
        self.customer = Client.objects.create(name='Client Hooks', address='1 rue')
        self.site = Building.objects.create(client=self.customer, name='Site Hooks')
        kind = EquipmentType.objects.create(name='Pompe')
        self.equipment = Equipment.objects.create(building=self.site, name='Pompe 1', serial_number='H-1',
                                                  equipment_type=kind, installed_at=timezone.localdate())
        start = timezone.now() + timedelta(days=1)
        self.ticket = MaintenanceTicket.objects.create(building=self.site, technician=self.tech,
                                                       planned_start=start, planned_end=start + timedelta(hours=1))
        self.client.force_login(self.manager)

    def test_only_active_modules_answer(self):
        self.register_module(PanelModule(), 'fake_module')
        self.register_module(PanelModule(), 'inactive_module', active=False)
        results = call_hook('register_detail_panels', target='client', obj=self.customer, request=None)
        self.assertEqual([name for name, _result in results], ['fake_module'])

    def test_unknown_hook_is_refused(self):
        with self.assertRaises(ValueError):
            collect('hook_inexistant')

    def test_broken_module_is_ignored(self):
        self.register_module(BrokenModule(), 'broken_module')
        self.register_module(PanelModule(), 'fake_module')
        with self.assertLogs('plugins_system.hooks', level='ERROR'):
            panels = collect('register_detail_panels', target='client', obj=self.customer, request=None)
        self.assertEqual(len(panels), 1)
        with self.assertLogs('plugins_system.hooks', level='ERROR'):
            response = self.client.get(reverse('client_detail', args=[self.customer.pk]))
        self.assertContains(response, 'module-client')

    def test_panels_on_every_detail_page(self):
        self.register_module(PanelModule(), 'fake_module')
        pages = {
            'client': reverse('client_detail', args=[self.customer.pk]),
            'building': reverse('building_detail', args=[self.site.pk]),
            'equipment': reverse('equipment_detail', args=[self.equipment.pk]),
            'technician': reverse('technician_detail', args=[self.tech.pk]),
            'ticket': reverse('ticket_detail', args=[self.ticket.pk]),
        }
        for target, url in pages.items():
            response = self.client.get(url)
            self.assertContains(response, f'module-{target}', msg_prefix=target)
            self.assertContains(response, f'Bloc {target}', msg_prefix=target)
        self.client.force_login(self.tech.user)
        response = self.client.get(reverse('technician_ticket_detail', args=[self.ticket.pk]))
        self.assertContains(response, 'module-technician_ticket')

    def test_ticket_panels_go_to_their_zone(self):
        """Fiche d'intervention : encarts ('side') dans l'en-tête, bloc 'main' (travail à faire) avant les onglets."""
        class ZoneModule:
            @hookimpl
            def register_detail_panels(self, target, obj, request):
                return [{'title': 'Bloc travail', 'zone': 'main', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'zone-main'}},
                        {'title': 'Bloc contexte', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'zone-side'}}]
        self.register_module(ZoneModule(), 'fake_module')
        html = self.client.get(reverse('ticket_detail', args=[self.ticket.pk])).content.decode()
        self.assertEqual((html.count('zone-main'), html.count('zone-side')), (1, 1))
        self.assertLess(html.index('zone-side'), html.index('zone-main'))
        self.assertLess(html.index('zone-main'), html.index('id="ticket-tabs-box"'))

    def test_bare_panel_has_no_wrapper(self):
        """Bloc `zone: 'bare'` : le module fournit son cadre, le Core ne l'habille pas."""
        class BareModule:
            @hookimpl
            def register_detail_panels(self, target, obj, request):
                return [{'title': 'Cadre du module', 'zone': 'bare', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'bloc-sans-cadre'}}]
        self.register_module(BareModule(), 'fake_module')
        response = self.client.get(reverse('client_detail', args=[self.customer.pk]))
        self.assertContains(response, 'bloc-sans-cadre')
        self.assertNotContains(response, 'smo-module-panel')

    def test_dashboard_droplets(self):
        """Tableau de bord : un droplet par module actif, trié par `order`, avec son lien ; module cassé ignoré."""
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Société Test'
        config.save()

        class DropletModule:
            @hookimpl
            def register_dashboard_widgets(self, request):
                return [{'title': 'Droplet B', 'icon': 'la-star', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'droplet-b', 'obj': 'x'}, 'order': 20, 'url': '/app/fake/'},
                        {'title': 'Droplet A', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'droplet-a', 'obj': request.user.username}, 'order': 10, 'wide': True}]

        class BrokenDroplet:
            @hookimpl
            def register_dashboard_widgets(self, request):
                raise RuntimeError("module cassé")

        dashboard = reverse('dashboard')
        self.assertNotContains(self.client.get(dashboard), 'smo-droplet')
        self.register_module(DropletModule(), 'fake_module')
        self.register_module(BrokenDroplet(), 'broken_module')
        self.register_module(DropletModule(), 'inactive_module', active=False)
        with self.assertLogs('plugins_system.hooks', level='ERROR'):
            html = self.client.get(dashboard).content.decode()
        self.assertEqual((html.count('droplet-a'), html.count('droplet-b')), (1, 1))
        self.assertLess(html.index('droplet-a'), html.index('droplet-b'))
        self.assertIn('droplet-a : chef_hooks', html)
        self.assertIn('href="/app/fake/"', html)
        self.assertIn('md:col-span-2', html)

    def test_dashboard_droplet_can_be_hidden(self):
        """Paramètres > Modules : l'administrateur masque ou réaffiche le droplet d'un module ; la gestion ne le peut pas."""
        from licensing.models import Plugin
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Société Test'
        config.save()

        class DropletModule:
            @hookimpl
            def register_dashboard_widgets(self, request):
                return [{'title': 'Droplet masquable', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'droplet-x', 'obj': 'y'}}]

        self.register_module(DropletModule(), 'fake_module')
        plugin = Plugin.objects.get(python_path='fake_module')
        toggle = reverse('plugin_dashboard_toggle', args=[plugin.pk])
        dashboard = reverse('dashboard')
        self.assertContains(self.client.get(dashboard), 'droplet-x')
        self.client.post(toggle, {'show': '0'})  # gestionnaire : refusé
        plugin.refresh_from_db()
        self.assertTrue(plugin.show_on_dashboard)
        admin = CustomUser.objects.create_user(username='admin_hooks', password='x', role='admin')
        self.client.force_login(admin)
        page = self.client.get(reverse('plugin_list'))
        self.assertContains(page, toggle)
        self.assertContains(page, 'aria-checked="true"')
        self.assertRedirects(self.client.post(toggle, {'show': '0'}), reverse('plugin_list'), fetch_redirect_response=False)
        plugin.refresh_from_db()
        self.assertFalse(plugin.show_on_dashboard)
        self.assertNotContains(self.client.get(dashboard), 'droplet-x')
        self.assertContains(self.client.get(reverse('plugin_list')), 'aria-checked="false"')
        self.client.get(toggle)  # GET : rien ne change
        self.client.post(toggle, {'show': '1'})
        plugin.refresh_from_db()
        self.assertTrue(plugin.show_on_dashboard)
        self.assertContains(self.client.get(dashboard), 'droplet-x')

    def test_dashboard_droplets_chosen_one_by_one(self):
        """Un module propose plusieurs droplets : l'administrateur active ceux qu'il veut ; un droplet masqué
        par défaut n'apparaît (ni n'est calculé) qu'une fois activé ; masquer le module les masque tous."""
        from licensing.models import Plugin
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Société Test'
        config.save()
        computed = []

        def latest():
            computed.append(1)
            return {'label': 'droplet-liste', 'obj': 'z'}

        class TwoDroplets:
            @hookimpl
            def register_dashboard_widgets(self, request):
                return [{'key': 'chiffres', 'title': 'Chiffres du module', 'template': 'fake_module/_panel.html',
                         'context': {'label': 'droplet-chiffres', 'obj': 'y'}},
                        {'key': 'derniers', 'title': 'Derniers éléments', 'default': False,
                         'template': 'fake_module/_panel.html', 'context': latest}]

        self.register_module(TwoDroplets(), 'fake_module')
        plugin = Plugin.objects.get(python_path='fake_module')
        toggle = reverse('plugin_dashboard_toggle', args=[plugin.pk])
        dashboard = reverse('dashboard')
        html = self.client.get(dashboard).content.decode()
        self.assertIn('droplet-chiffres', html)
        self.assertNotIn('droplet-liste', html)
        self.assertEqual(computed, [])
        self.client.post(toggle, {'droplet': 'derniers', 'show': '1'})  # gestionnaire : refusé
        plugin.refresh_from_db()
        self.assertEqual(plugin.dashboard_droplets, {})
        admin = CustomUser.objects.create_user(username='admin_droplets', password='x', role='admin')
        self.client.force_login(admin)
        page = self.client.get(reverse('plugin_list')).content.decode()
        self.assertIn('Chiffres du module', page)
        self.assertIn('Derniers éléments', page)
        self.assertIn('value="derniers"', page)
        self.client.post(toggle, {'droplet': 'derniers', 'show': '1'})
        self.client.post(toggle, {'droplet': 'chiffres', 'show': '0'})
        plugin.refresh_from_db()
        self.assertEqual(plugin.dashboard_droplets, {'derniers': True, 'chiffres': False})
        self.assertTrue(plugin.show_on_dashboard)
        html = self.client.get(dashboard).content.decode()
        self.assertIn('droplet-liste', html)
        self.assertNotIn('droplet-chiffres', html)
        self.client.post(toggle, {'show': '0'})  # module entier masqué
        html = self.client.get(dashboard).content.decode()
        self.assertNotIn('droplet-liste', html)
        self.assertNotIn('smo-droplet', html)

    def test_dashboard_layout_by_admin(self):
        """Tableau de bord sur mesure : l'administrateur enregistre des rangées de 1 à 3 colonnes pour tout le monde ;
        droplet non placé ajouté à la fin ; repères inconnus ou doublés ignorés ; gestionnaire refusé ; retour au défaut."""
        import json
        from system.models import SystemConfiguration
        config = SystemConfiguration.get_instance()
        config.company_name = 'Société Test'
        config.save()

        class ThreeDroplets:
            @hookimpl
            def register_dashboard_widgets(self, request):
                return [{'key': k, 'title': k, 'template': 'fake_module/_panel.html',
                         'context': {'label': 'droplet-' + k, 'obj': 'y'}, 'order': i}
                        for i, k in enumerate(('un', 'deux', 'trois'))]

        self.register_module(ThreeDroplets(), 'fake_module')
        dashboard, save = reverse('dashboard'), reverse('dashboard_layout')
        html = self.client.get(dashboard).content.decode()
        self.assertIn('md:grid-cols-3', html)
        self.assertNotIn('data-save-url', html)  # gestionnaire : pas de « Personnaliser »
        layout = {'rows': [{'cols': 1, 'cells': [['fake_module:trois']]},
                           {'cols': 2, 'cells': [['fake_module:un', 'inconnu:x'], ['fake_module:trois']]}]}
        response = self.client.post(save, json.dumps(layout), content_type='application/json')
        self.assertEqual(response.status_code, 302)  # gestionnaire refusé
        config.refresh_from_db()
        self.assertFalse(config.dashboard_layout)
        admin = CustomUser.objects.create_user(username='admin_layout', password='x', role='admin')
        self.client.force_login(admin)
        self.assertIn('data-save-url', self.client.get(dashboard).content.decode())
        self.assertEqual(self.client.get(save).status_code, 405)
        response = self.client.post(save, json.dumps(layout), content_type='application/json')
        self.assertEqual(response.json(), {'ok': True})
        config.refresh_from_db()
        self.assertEqual(config.dashboard_layout['rows'][1]['cells'], [['fake_module:un', 'inconnu:x'], []])
        html = self.client.get(dashboard).content.decode()
        rows = html[html.index('data-smo-rows'):]
        # Rangée pleine largeur avec « trois », puis 2 colonnes avec « un », puis « deux » non placé à la fin.
        self.assertLess(rows.index('droplet-trois'), rows.index('md:grid-cols-2'))
        self.assertLess(rows.index('md:grid-cols-2'), rows.index('droplet-un'))
        self.assertLess(rows.index('droplet-un'), rows.index('droplet-deux'))
        self.assertEqual(rows.count('droplet-trois'), 1)
        self.assertEqual(self.client.post(save, 'pas du json', content_type='application/json').status_code, 400)
        self.client.post(save, json.dumps({'rows': []}), content_type='application/json')
        config.refresh_from_db()
        self.assertEqual(config.dashboard_layout, {})

    def test_no_module_no_panel(self):
        response = self.client.get(reverse('client_detail', args=[self.customer.pk]))
        self.assertNotContains(response, 'smo-module-panel')

    def test_form_fields_are_added_shown_and_saved(self):
        module = self.register_module(PanelModule(), 'fake_module')
        for url in (reverse('ticket_create'), reverse('client_create'),
                    reverse('building_create') + f'?client={self.customer.pk}',
                    reverse('equipment_create') + f'?building={self.site.pk}'):
            self.assertContains(self.client.get(url), 'Référence externe', msg_prefix=url)
        self.client.post(reverse('ticket_create'), {
            'client': self.customer.pk, 'building': self.site.pk, 'equipment': '', 'technician': self.tech.pk,
            'type': 'repair', 'planned_date': '2026-12-22', 'start_time_slot': '09:00', 'duration_seconds': 3600,
            'description': 'x', 'fake_reference': 'CH-1'})
        self.client.post(reverse('building_create') + f'?client={self.customer.pk}', {
            'name': 'Site 2', 'street': 'Rue', 'house_number': '1', 'postal_code': '4000', 'city': 'Liège',
            'country': 'BE', 'fake_reference': 'L-2'})
        self.client.post(reverse('client_create'), {'name': 'Client 2', 'address': '2 rue', 'contact_name': 'C.', 'email': 'c2@example.com', 'fake_reference': 'C-3'})
        names = [(form_name, reference) for form_name, _pk, reference in module.saved]
        self.assertIn(('ticket', 'CH-1'), names)
        self.assertIn(('building', 'L-2'), names)
        self.assertIn(('client', 'C-3'), names)

    def test_broken_module_does_not_break_forms(self):
        self.register_module(BrokenModule(), 'broken_module')
        with self.assertLogs('plugins_system.hooks', level='ERROR'):
            self.assertEqual(self.client.get(reverse('ticket_create')).status_code, 200)
