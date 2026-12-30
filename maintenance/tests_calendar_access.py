"""
Tests : contrôle d'accès de la vue JSON du calendrier (`api_events`), réservée à la gestion comme les
autres vues du module. Chaque variante de la requête (vue globale, un technicien, plusieurs techniciens)
est vérifiée pour un visiteur non connecté, un technicien et un gestionnaire.
"""

from datetime import timedelta

from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.models import MaintenanceTicket


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CalendarEventsAccessTestCase(TestCase):

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_cal_acces', password='x', role='manager')
        self.tech_user = CustomUser.objects.create_user(username='tech_cal_acces', password='x', role='technician')
        self.tech = self.tech_user.technician_profile
        customer = Client.objects.create(name='Client Calendrier Acces', address='1 rue')
        site = Building.objects.create(client=customer, name='Site Calendrier', address='1 rue')
        kind = EquipmentType.objects.create(name='Porte')
        equipment = Equipment.objects.create(building=site, name='Porte Cal', serial_number='CAL-1',
                                             equipment_type=kind, installed_at=timezone.localdate())
        start = timezone.now() + timedelta(days=1)
        self.ticket = MaintenanceTicket.objects.create(equipment=equipment, type='maintenance', technician=self.tech,
                                                       planned_start=start, planned_end=start + timedelta(hours=2))

    def variants(self):
        """Les trois formes de la requête : vue globale, un technicien, plusieurs techniciens."""
        url = reverse('api_events')
        return (url, f'{url}?technician={self.tech.pk}', f'{url}?technicians={self.tech.pk}')

    def assert_refused(self, http, status=302):
        """
        Refusé sans aucune donnée du planning : un anonyme est redirigé vers la connexion ; un connecté sans le
        droit reçoit 403 (décision D1).
        """
        for url in self.variants():
            with self.subTest(url=url):
                response = http.get(url)
                self.assertEqual(response.status_code, status)
                if status == 302:
                    self.assertTrue(response.url.startswith(reverse('login')), response.url)
                self.assertNotIn(b'Client Calendrier Acces', response.content)

    def test_anonymous_is_refused(self):
        self.assert_refused(HttpClient())

    def test_technician_is_refused(self):
        http = HttpClient()
        http.force_login(self.tech_user)
        self.assert_refused(http, status=403)

    def test_manager_reads_every_variant(self):
        http = HttpClient()
        http.force_login(self.manager)
        expected_ids = (self.ticket.pk, self.ticket.pk, f'{self.ticket.pk}-{self.tech.pk}')
        for url, expected_id in zip(self.variants(), expected_ids):
            with self.subTest(url=url):
                response = http.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([event['id'] for event in response.json()], [expected_id])
                self.assertContains(response, 'Client Calendrier Acces')
