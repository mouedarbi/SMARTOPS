"""
Tests : types d'intervention en base (#72), leur gestion dans les Paramètres (#73) et leurs API (#74).
"""
import re
from datetime import timedelta

from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventory.models import Building, Client
from maintenance.forms import MaintenanceTicketForm
from maintenance.models import MaintenanceTicket, TicketType, ticket_types


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TicketTypeTestCase(TestCase):

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_types', password='x', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_types', password='x',
                                                   role='technician').technician_profile
        self.customer = Client.objects.create(name='Client Types', address='1 rue')
        self.site = Building.objects.create(client=self.customer, name='Site T', city='Namur')
        self.web = HttpClient()
        self.web.force_login(self.manager)
        self.works = TicketType.objects.create(code='works', label_fr='Travaux', label_nl='Werken',
                                               label_en='Works', color='#86efac', selectable=False,
                                               module='visite-chantier', position=40)

    def ticket(self, type_code, start=None, technician=None):
        start = start or timezone.now() + timedelta(days=3)
        return MaintenanceTicket.objects.create(building=self.site, technician=technician or self.tech,
                                                type=type_code, planned_start=start,
                                                planned_end=start + timedelta(hours=2))

    def form_data(self, **extra):
        day = timezone.localdate() + timedelta(days=3)
        data = {'client': self.customer.pk, 'building': self.site.pk, 'equipment': '', 'technician': self.tech.pk,
                'type': 'repair', 'planned_date': day.isoformat(), 'start_time_slot': '09:00',
                'duration_seconds': 3600, 'description': 'Intervention.'}
        data.update(extra)
        return data

    # --- Table des types (#72) ---------------------------------------------------------------

    def test_core_types_are_created_and_labels_follow_the_language(self):
        self.assertEqual([t.code for t in TicketType.objects.all()], ['maintenance', 'repair', 'emergency', 'works'])
        ticket = self.ticket('repair')
        self.assertEqual(ticket.get_type_display(), 'Dépannage / Réparation')
        with translation.override('nl'):
            self.assertEqual(ticket.get_type_display(), 'Panne / Herstelling')
        self.assertEqual(self.ticket('works').type_color, '#86efac')
        self.assertEqual(self.ticket('inconnu').get_type_display(), 'inconnu')

    def test_intervention_screen_offers_selectable_types_only(self):
        form = MaintenanceTicketForm()
        self.assertEqual([code for code, _label in form.fields['type'].choices], ['maintenance', 'repair', 'emergency'])
        response = self.web.post(reverse('ticket_create'), self.form_data(type='works'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MaintenanceTicket.objects.exists())
        # Un écran de module demande son type : seul celui-là.
        form = MaintenanceTicketForm(self.form_data(type='works'), ticket_types=['works'])
        self.assertEqual([code for code, _label in form.fields['type'].choices], ['works'])
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().get_type_display(), 'Travaux')
        # Un ticket de travaux existant garde son type dans l'écran Intervention.
        ticket = MaintenanceTicket.objects.get()
        self.assertIn('works', [code for code, _label in MaintenanceTicketForm(instance=ticket).fields['type'].choices])

    def test_overlap_follows_the_type_setting(self):
        start = timezone.make_aware(timezone.datetime.combine(timezone.localdate() + timedelta(days=3),
                                                              timezone.datetime.min.time())) + timedelta(hours=9)
        self.ticket('maintenance', start=start)
        self.assertFalse(MaintenanceTicketForm(self.form_data(type='repair')).is_valid())
        self.assertTrue(MaintenanceTicketForm(self.form_data(type='emergency')).is_valid())
        TicketType.objects.filter(code='repair').update(allows_overlap=True)
        TicketType.objects.get(code='repair').save()   # vide le cache des types
        self.assertTrue(MaintenanceTicketForm(self.form_data(type='repair')).is_valid())

    def test_planning_colors_and_legend_come_from_the_table(self):
        TicketType.objects.filter(code='repair').update(color='#123456')
        TicketType.objects.get(code='repair').save()
        self.ticket('repair')
        page = self.web.get(reverse('ticket_create'))
        self.assertContains(page, '.smo-type-repair { --smo-band: #123456; }')
        # Pas de bloc <style> imbriqué : sinon la fin du CSS s'affiche en texte sous le planning.
        tags = re.findall(r'<style|</style>', page.content.decode())
        self.assertEqual(tags, ['<style', '</style>'] * (len(tags) // 2))
        self.assertContains(page, 'smo-type-works')
        listing = self.web.get(reverse('ticket_list') + '?tab=toutes')
        self.assertContains(listing, 'border-color: #123456;')

    # --- Paramètres (#73) ---------------------------------------------------------------------

    def test_settings_list_create_edit(self):
        page = self.web.get(reverse('ticket_type_list'))
        self.assertContains(page, 'Travaux')
        self.assertContains(page, 'visite-chantier')
        response = self.web.post(reverse('ticket_type_create'), {
            'code': 'audit', 'label_fr': 'Audit', 'label_nl': 'Audit', 'label_en': 'Audit', 'color': '#0ea5e9',
            'position': 50, 'selectable': 'on', 'is_active': 'on'})
        self.assertRedirects(response, reverse('ticket_type_list'))
        audit = TicketType.objects.get(code='audit')
        self.assertIn('audit', [code for code, _label in MaintenanceTicketForm().fields['type'].choices])
        # Le code ne change plus ; le reste se modifie.
        self.web.post(reverse('ticket_type_edit', args=[audit.pk]), {
            'code': 'autre', 'label_fr': 'Audit sécurité', 'color': '#0ea5e9', 'position': 50, 'is_active': 'on'})
        audit.refresh_from_db()
        self.assertEqual((audit.code, audit.label_fr, audit.selectable), ('audit', 'Audit sécurité', False))
        self.assertNotIn('audit', [code for code, _label in MaintenanceTicketForm().fields['type'].choices])
        self.assertFalse(TicketType.objects.filter(code='autre').exists())
        technician_web = HttpClient()
        technician_web.force_login(self.tech.user)
        self.assertEqual(technician_web.get(reverse('ticket_type_list')).status_code, 302)

    def test_used_or_module_types_are_not_deleted(self):
        self.ticket('repair')
        repair = TicketType.objects.get(code='repair')
        self.web.post(reverse('ticket_type_delete', args=[repair.pk]))
        self.web.post(reverse('ticket_type_delete', args=[self.works.pk]))
        self.assertTrue(TicketType.objects.filter(code__in=['repair', 'works']).count() == 2)
        maintenance = TicketType.objects.get(code='maintenance')
        self.web.post(reverse('ticket_type_delete', args=[maintenance.pk]))
        self.assertFalse(TicketType.objects.filter(code='maintenance').exists())
        self.assertNotIn('maintenance', ticket_types())

    # --- API (#74) ---------------------------------------------------------------------------

    def test_internal_api_creates_a_module_type_once(self):
        from maintenance import interne
        created = interne.type_intervention('inspection', 'Inspection', 'Inspectie', 'Inspection', color='#f59e0b',
                                            module='module-test')
        self.assertEqual((created['code'], created['selectable'], created['module']),
                         ('inspection', False, 'module-test'))
        inspection = TicketType.objects.get(code='inspection')
        self.assertEqual(inspection.position, 50)
        # Réglages de l'admin gardés : un second appel ne les écrase pas.
        TicketType.objects.filter(code='inspection').update(label_fr='Inspection annuelle', is_active=False)
        TicketType.objects.get(code='inspection').save()
        again = interne.type_intervention('inspection', 'Inspection', color='#000000', module='module-test')
        self.assertEqual((again['label'], again['color'], again['is_active']), ('Inspection annuelle', '#f59e0b', False))
        self.assertNotIn('inspection', [t['code'] for t in interne.types_intervention()])
        self.assertIn('inspection', [t['code'] for t in interne.types_intervention(active_only=False)])

    def test_web_api_lists_active_types_in_the_user_language(self):
        api = APIClient()
        self.assertEqual(api.get('/api/v1/ticket-types/').status_code, 401)
        api.force_authenticate(self.tech.user)
        response = api.get('/api/v1/ticket-types/', HTTP_ACCEPT_LANGUAGE='nl')
        self.assertEqual(response.status_code, 200)
        codes = [t['code'] for t in response.json()]
        self.assertEqual(codes, ['maintenance', 'repair', 'emergency', 'works'])
        works = response.json()[-1]
        self.assertEqual((works['color'], works['selectable'], works['module']), ('#86efac', False, 'visite-chantier'))
        # API des tickets : type inconnu refusé, type d'un module accepté.
        manager_api = APIClient()
        manager_api.force_authenticate(self.manager)
        start = timezone.now() + timedelta(days=5)
        data = {'building': self.site.pk, 'type': 'inconnu', 'planned_start': start.isoformat(),
                'planned_end': (start + timedelta(hours=1)).isoformat(), 'description': 'x'}
        self.assertEqual(manager_api.post('/api/v1/tickets/', data).status_code, 400)
        data['type'] = 'works'
        self.assertEqual(manager_api.post('/api/v1/tickets/', data).status_code, 201)
