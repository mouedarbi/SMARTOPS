"""
Tests : lieu obligatoire sur le ticket, équipement facultatif (issue « Ticket : lieu obligatoire »).
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from inventory.services import ArchiveError, archive, open_tickets
from maintenance.models import MaintenanceTicket
from maintenance.services import equipment_history


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TicketSiteTestCase(TestCase):

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_lieu', password='x', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_lieu', password='x', role='technician').technician_profile
        self.customer = Client.objects.create(name='Client Lieu', address='1 rue')
        self.site = Building.objects.create(client=self.customer, name='Site A', city='Liège')
        self.other_site = Building.objects.create(client=self.customer, name='Site B')
        kind = EquipmentType.objects.create(name='Porte')
        self.equipment = Equipment.objects.create(building=self.site, name='Porte 1', serial_number='P-1', equipment_type=kind, installed_at=timezone.localdate())
        self.foreign_equipment = Equipment.objects.create(building=self.other_site, name='Porte 2', serial_number='P-2', equipment_type=kind, installed_at=timezone.localdate())
        self.web = HttpClient()
        self.web.force_login(self.manager)
        self.start = timezone.now() + timedelta(days=2)

    def _post(self, **extra):
        data = {'client': self.customer.pk, 'building': self.site.pk, 'equipment': '', 'technician': self.tech.pk,
                'type': 'repair', 'planned_date': '2026-12-21', 'start_time_slot': '09:00',
                'duration_seconds': 3600, 'description': 'Réparer la serrure.'}
        data.update(extra)
        return self.web.post(reverse('ticket_create'), data)

    def test_ticket_without_equipment_on_a_site(self):
        self._post()
        ticket = MaintenanceTicket.objects.get()
        self.assertIsNone(ticket.equipment)
        self.assertEqual(ticket.building, self.site)
        self.assertEqual(ticket.subject, 'Site A')
        for url in (reverse('ticket_detail', args=[ticket.pk]), reverse('ticket_list') + '?tab=toutes',
                    reverse('ticket_update', args=[ticket.pk])):
            response = self.web.get(url)
            self.assertEqual(response.status_code, 200, url)
        self.assertNotContains(self.web.get(reverse('ticket_detail', args=[ticket.pk])), "Voir la fiche de l")
        self.assertEqual(equipment_history(ticket), [])
        tech_web = HttpClient()
        tech_web.force_login(self.tech.user)
        self.assertEqual(tech_web.get(reverse('technician_ticket_detail', args=[ticket.pk])).status_code, 200)

    def test_site_is_required_and_equipment_must_be_on_it(self):
        self._post(building='')
        self._post(equipment=self.foreign_equipment.pk)
        self.assertFalse(MaintenanceTicket.objects.exists())
        with self.assertRaises(ValidationError):
            MaintenanceTicket(building=self.site, equipment=self.foreign_equipment,
                              planned_start=self.start, planned_end=self.start + timedelta(hours=1)).full_clean()

    def test_site_comes_from_equipment_when_missing(self):
        ticket = MaintenanceTicket.objects.create(equipment=self.equipment, planned_start=self.start,
                                                  planned_end=self.start + timedelta(hours=1))
        self.assertEqual(ticket.building, self.site)

    def test_open_ticket_without_equipment_blocks_site_archiving(self):
        MaintenanceTicket.objects.create(building=self.other_site, planned_start=self.start,
                                         planned_end=self.start + timedelta(hours=1))
        self.assertEqual(open_tickets(self.other_site).count(), 1)
        self.assertEqual(open_tickets(self.customer).count(), 1)
        self.assertEqual(open_tickets(self.foreign_equipment).count(), 0)
        with self.assertRaises(ArchiveError):
            archive(self.other_site)

    def test_api_ticket_with_site_only(self):
        api = APIClient()
        api.force_authenticate(self.manager)
        payload = {'type': 'repair', 'description': 'x', 'planned_start': self.start.isoformat(),
                   'planned_end': (self.start + timedelta(hours=1)).isoformat()}
        self.assertEqual(api.post('/api/v1/tickets/', payload, format='json').status_code, 400)
        response = api.post('/api/v1/tickets/', {**payload, 'building': self.site.pk}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertIsNone(response.json()['equipment_detail'])
        self.assertEqual(response.json()['building_detail']['name'], 'Site A')
        response = api.post('/api/v1/tickets/', {**payload, 'equipment': self.equipment.pk}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['building'], self.site.pk)
        response = api.post('/api/v1/tickets/', {**payload, 'building': self.site.pk,
                                                 'equipment': self.foreign_equipment.pk}, format='json')
        self.assertEqual(response.status_code, 400)
