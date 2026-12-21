"""
Fichier : tests.py
Projet : SMARTOPS (Core Application)
Application : inventory
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Tests des vues d'inventaire (clients, lieux, équipements, étiquettes et rapport public).
"""

from django.test import TestCase, Client as HttpClient, override_settings
from django.urls import reverse
from django.utils import timezone
from datetime import date, timedelta
from accounts.models import CustomUser
from maintenance.models import MaintenanceTicket
from .models import Client, Building, Equipment, EquipmentType, EquipmentTypeField


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class InventoryModelsTest(TestCase):
    def setUp(self):
        self.client_obj = Client.objects.create(
            name="Client Test",
            address="123 Rue de Paris",
            contact_name="Jean Dupont",
            email="jean@test.com",
            phone="0123456789",
            vat_number="FR123456789"
        )
        self.building = Building.objects.create(
            client=self.client_obj,
            name="Bâtiment A",
            address="456 Avenue de Lyon"
        )
        self.equipment_type = EquipmentType.objects.create(name="elevator")
        self.equipment = Equipment.objects.create(
            building=self.building,
            name="Ascenseur 1",
            equipment_type=self.equipment_type,
            serial_number="SN123456",
            installed_at=date(2025, 1, 1)
        )

    def test_client_creation(self):
        self.assertEqual(str(self.client_obj), "Client Test")
        self.assertTrue(self.client_obj.is_active)
        self.assertEqual(self.client_obj.phone, "0123456789")
        self.assertEqual(self.client_obj.vat_number, "FR123456789")

    def test_building_creation(self):
        self.assertEqual(str(self.building), "Bâtiment A (Client Test)")
        self.assertEqual(self.building.client, self.client_obj)

    def test_equipment_creation(self):
        self.assertEqual(str(self.equipment), "Ascenseur 1 (SN123456)")
        self.assertEqual(self.equipment.building, self.building)
        self.assertEqual(self.equipment.equipment_type, self.equipment_type)


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class InventoryWebViewsTestCase(TestCase):
    def setUp(self):
        self.manager = CustomUser.objects.create_user(
            username='inventory_manager',
            password='Password123!',
            role='manager'
        )
        self.client_obj = Client.objects.create(
            name="Société Alpha SPRL",
            address="Rue Royale 10, 1000 Bruxelles",
            contact_name="Marc Lambert",
            email="contact@alpha.be",
            phone="+32 2 123 45 67",
            vat_number="BE0123456789"
        )
        self.building = Building.objects.create(
            client=self.client_obj,
            name="Siège Social",
            address="Rue Royale 10, 1000 Bruxelles"
        )
        self.eq_type = EquipmentType.objects.create(name="Centrale Incendie")
        self.equipment = Equipment.objects.create(
            building=self.building,
            name="Centrale SSI Nord",
            equipment_type=self.eq_type,
            serial_number="SSI-2025-001",
            installed_at=date(2025, 3, 1)
        )
        self.http_client = HttpClient()
        self.http_client.login(username='inventory_manager', password='Password123!')

    def test_client_update_view_post_by_manager(self):
        """F2 : Vérifie la mise à jour des coordonnées d'un client par un gestionnaire via l'IHM."""
        url = reverse('client_update', kwargs={'pk': self.client_obj.id})
        data = {
            'name': 'Société Alpha SPRL (Modifiée)',
            'address': 'Avenue Louise 50, 1050 Bruxelles',
            'contact_name': 'Marc Lambert Senior',
            'email': 'direction@alpha.be',
            'phone': '+32 2 987 65 43',
            'vat_number': 'BE0123456789',
            'is_active': True
        }
        response = self.http_client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        self.client_obj.refresh_from_db()
        self.assertEqual(self.client_obj.name, 'Société Alpha SPRL (Modifiée)')
        self.assertEqual(self.client_obj.contact_name, 'Marc Lambert Senior')
        self.assertEqual(self.client_obj.email, 'direction@alpha.be')

    def test_equipment_detail_view_shows_intervention_history(self):
        """F3 : Vérifie que la vue détail d'un équipement transmet l'historique de ses tickets d'intervention."""
        now = timezone.now()
        ticket1 = MaintenanceTicket.objects.create(
            equipment=self.equipment,
            type='repair',
            status='done',
            planned_start=now - timedelta(days=2),
            planned_end=now - timedelta(days=2, hours=-2),
            effective_start=now - timedelta(days=2),
            effective_end=now - timedelta(days=2, hours=-1),
            description='Remplacement batterie backup'
        )
        ticket2 = MaintenanceTicket.objects.create(
            equipment=self.equipment,
            type='maintenance',
            status='planned',
            planned_start=now + timedelta(days=5),
            planned_end=now + timedelta(days=5, hours=2),
            description='Contrôle annuel des détecteurs'
        )

        url = reverse('equipment_detail', kwargs={'pk': self.equipment.id})
        response = self.http_client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['equipment'], self.equipment)
        tickets_in_context = list(response.context['tickets'])
        self.assertIn(ticket1, tickets_in_context)
        self.assertIn(ticket2, tickets_in_context)
        # Chaque intervention de l'historique ouvre la fiche de son ticket (issue #30).
        for ticket in (ticket1, ticket2):
            self.assertContains(response, f'href="{reverse("ticket_detail", args=[ticket.id])}"')

    def test_equipment_type_create_and_custom_field_addition(self):
        """F4 : Vérifie la création d'un type d'équipement et l'ajout de champs personnalisés (typés)."""
        # 1. Création d'un nouveau type
        type_url = reverse('equipment_type_list')
        response = self.http_client.post(type_url, {'name': 'Groupe Électrogène'}, follow=True)
        self.assertEqual(response.status_code, 200)
        new_type = EquipmentType.objects.get(name='Groupe Électrogène')

        # 2. Ajout d'un champ personnalisé (type number)
        field_url = reverse('equipment_type_detail', kwargs={'pk': new_type.id})
        field_data = {
            'field_name': 'Puissance (kVA)',
            'field_type': 'number',
            'required': True
        }
        response = self.http_client.post(field_url, field_data, follow=True)
        self.assertEqual(response.status_code, 200)

        # Vérification en base
        custom_field = EquipmentTypeField.objects.filter(equipment_type=new_type, field_name='Puissance (kVA)').first()
        self.assertIsNotNone(custom_field)
        self.assertEqual(custom_field.field_type, 'number')
        self.assertTrue(custom_field.required)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CreationFromParentTests(TestCase):
    """Un lieu se crée depuis la fiche de son client, un équipement depuis la fiche de son lieu :
    le parent est fixé, jamais choisi dans une liste, et le client d'un lieu ne change pas."""

    def setUp(self):
        CustomUser.objects.create_user(username='gestion', password='Password123!', role='manager')
        self.alpha = Client.objects.create(name="Société Alpha", address="Rue Royale 10", contact_name="Marc",
                                           email="alpha@example.be", phone="0", vat_number="BE0123456789")
        self.beta = Client.objects.create(name="Société Beta", address="Rue Haute 1", contact_name="Anne",
                                          email="beta@example.be", phone="0", vat_number="BE0987654321")
        self.building = Building.objects.create(client=self.alpha, name="Siège", address="Rue Royale 10")
        self.eq_type = EquipmentType.objects.create(name="Centrale Incendie")
        self.http = HttpClient()
        self.http.login(username='gestion', password='Password123!')

    def test_building_form_shows_the_client_without_a_select(self):
        response = self.http.get(reverse('building_create') + f'?client={self.alpha.pk}')
        self.assertContains(response, 'Société Alpha')
        self.assertNotContains(response, 'name="client"')
        self.assertNotContains(response, 'Société Beta')

    def test_building_is_created_for_the_client_of_the_url(self):
        response = self.http.post(reverse('building_create') + f'?client={self.alpha.pk}',
                                  {'name': 'Entrepôt', 'street': 'Rue du Port', 'house_number': '2', 'postal_code': '1000',
                                   'city': 'Bruxelles', 'country': 'BE', 'client': self.beta.pk})
        self.assertRedirects(response, reverse('client_detail', args=[self.alpha.pk]), fetch_redirect_response=False)
        self.assertEqual(Building.objects.get(name='Entrepôt').client, self.alpha)

    def test_building_creation_without_client_goes_back_to_the_list(self):
        for query in ('', '?client=999', '?client=abc'):
            response = self.http.get(reverse('building_create') + query)
            self.assertRedirects(response, reverse('building_list'), fetch_redirect_response=False)
        self.assertEqual(Building.objects.count(), 1)

    def test_building_update_never_changes_its_client(self):
        self.http.post(reverse('building_update', args=[self.building.pk]),
                       {'name': 'Siège rénové', 'street': 'Rue Royale', 'house_number': '10', 'postal_code': '1000',
                        'city': 'Bruxelles', 'country': 'BE', 'client': self.beta.pk})
        self.building.refresh_from_db()
        self.assertEqual((self.building.name, self.building.client), ('Siège rénové', self.alpha))

    def test_equipment_form_shows_the_building_and_its_client(self):
        response = self.http.get(reverse('equipment_create') + f'?building={self.building.pk}')
        self.assertContains(response, 'Siège — Société Alpha')
        self.assertNotContains(response, 'name="building"')

    def test_equipment_is_created_in_the_building_of_the_url(self):
        other = Building.objects.create(client=self.beta, name="Usine", address="Rue Haute 1")
        response = self.http.post(reverse('equipment_create') + f'?building={self.building.pk}', {
            'name': 'Centrale Nord', 'equipment_type': self.eq_type.pk, 'serial_number': 'SN-1',
            'installed_at': '2026-01-15', 'building': other.pk})
        self.assertRedirects(response, reverse('building_detail', args=[self.building.pk]), fetch_redirect_response=False)
        self.assertEqual(Equipment.objects.get(serial_number='SN-1').building, self.building)

    def test_equipment_creation_without_building_goes_back_to_the_list(self):
        response = self.http.get(reverse('equipment_create'))
        self.assertRedirects(response, reverse('equipment_list'), fetch_redirect_response=False)

    def test_lists_no_longer_offer_a_creation_button(self):
        self.assertNotContains(self.http.get(reverse('building_list')), reverse('building_create'))
        self.assertNotContains(self.http.get(reverse('equipment_list')), reverse('equipment_create'))


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class EquipmentCustomFieldsFormTests(TestCase):
    """Le formulaire d'ajout d'un équipement propose les champs personnalisés du type choisi, les
    valide (obligation, format) avec un message sous le champ, et les enregistre dans custom_fields."""

    def setUp(self):
        CustomUser.objects.create_user(username='gestion', password='Password123!', role='manager')
        client = Client.objects.create(name="Société Alpha", address="Rue Royale 10", contact_name="Marc",
                                       email="alpha@example.be", phone="0", vat_number="BE0123456789")
        self.building = Building.objects.create(client=client, name="Siège", address="Rue Royale 10")
        self.detector = EquipmentType.objects.create(name="Détecteur de fumée")
        self.battery = EquipmentTypeField.objects.create(equipment_type=self.detector, field_name="Autonomie pile (ans)",
                                                         field_type='number', required=True)
        self.made = EquipmentTypeField.objects.create(equipment_type=self.detector, field_name="Date de fabrication",
                                                      field_type='date', required=True)
        self.note = EquipmentTypeField.objects.create(equipment_type=self.detector, field_name="Remarque",
                                                      field_type='text', required=False)
        self.lift = EquipmentType.objects.create(name="Ascenseur")
        self.capacity = EquipmentTypeField.objects.create(equipment_type=self.lift, field_name="Capacité (kg)",
                                                          field_type='number', required=True)
        self.http = HttpClient()
        self.http.login(username='gestion', password='Password123!')
        self.url = reverse('equipment_create') + f'?building={self.building.pk}'

    def post(self, **custom):
        data = {'name': 'Détecteur hall', 'equipment_type': self.detector.pk, 'serial_number': 'DF-1',
                'installed_at': '2026-01-15', **custom}
        return self.http.post(self.url, data)

    def test_form_offers_the_custom_fields_of_each_type(self):
        response = self.http.get(self.url)
        self.assertContains(response, 'Autonomie pile (ans) *')
        self.assertContains(response, 'Capacité (kg) *')
        self.assertContains(response, f'data-equipment-type="{self.detector.pk}"')

    def test_custom_fields_are_saved_with_their_type(self):
        response = self.post(**{f'cf_{self.battery.pk}': '10', f'cf_{self.made.pk}': '2025-06-01',
                                f'cf_{self.note.pk}': 'Hall d\'entrée'})
        self.assertEqual(response.status_code, 302)
        equipment = Equipment.objects.get(serial_number='DF-1')
        self.assertEqual(equipment.custom_fields, {'Autonomie pile (ans)': 10, 'Date de fabrication': '2025-06-01',
                                                   'Remarque': "Hall d'entrée"})

    def test_missing_required_field_shows_a_message_instead_of_a_server_error(self):
        response = self.post(**{f'cf_{self.battery.pk}': '10'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce champ est requis pour ce type d&#x27;équipement.")
        self.assertFalse(Equipment.objects.exists())

    def test_invalid_number_or_date_is_refused(self):
        response = self.post(**{f'cf_{self.battery.pk}': 'dix', f'cf_{self.made.pk}': '31/31/2025'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context['form'].errors), {f'cf_{self.battery.pk}', f'cf_{self.made.pk}'})
        self.assertFalse(Equipment.objects.exists())

    def test_fields_of_another_type_are_neither_required_nor_saved(self):
        self.post(**{f'cf_{self.battery.pk}': '7.5', f'cf_{self.made.pk}': '2025-06-01',
                     f'cf_{self.capacity.pk}': 'pas un nombre'})
        equipment = Equipment.objects.get(serial_number='DF-1')
        self.assertEqual(equipment.custom_fields, {'Autonomie pile (ans)': 7.5, 'Date de fabrication': '2025-06-01'})


@override_settings(SECURE_SSL_REDIRECT=False)
class EquipmentPublicReportTests(TestCase):
    """Page publique du certificat (scan QR) : conformité et échéances, sans propriétaire ni interventions."""

    def setUp(self):
        from datetime import date, timedelta
        from django.utils import timezone
        from accounts.models import CustomUser
        from maintenance.models import MaintenanceTicket
        from system.models import SystemConfiguration
        self.timedelta, self.timezone, self.Ticket = timedelta, timezone, MaintenanceTicket
        client = Client.objects.create(name='Hôtel Confidentiel', address='1 rue Secrète')
        building = Building.objects.create(client=client, name='Aile Est', address='12 avenue Privée')
        self.equipment = Equipment.objects.create(
            building=building, name='Extincteur couloir', equipment_type=EquipmentType.objects.create(name='Extincteur'),
            serial_number='SN-EXT-001-01-1234', installed_at=date(2024, 3, 1),
        )
        self.tech = CustomUser.objects.create_user(
            username='tech_pub', password='x', role='technician', first_name='Jeanne', last_name='Martin',
        ).technician_profile
        config = SystemConfiguration.get_instance()
        config.company_name, config.company_phone = 'Maintenance SA', '+32 2 000 00 00'
        config.save()
        self.url = reverse('equipment_public_report', args=[self.equipment.serial_number])

    def _done(self, type_, days_ago):
        end = self.timezone.now() - self.timedelta(days=days_ago)
        return self.Ticket.objects.create(
            equipment=self.equipment, technician=self.tech, type=type_, status='done',
            planned_start=end - self.timedelta(hours=1), planned_end=end,
            effective_start=end - self.timedelta(hours=1), effective_end=end,
            intervention_report='Rapport confidentiel',
        )

    def test_only_maintenance_makes_the_device_compliant(self):
        self._done('repair', 10)
        self.assertContains(self.client.get(self.url), 'NON CONFORME')
        self._done('maintenance', 30)
        self.assertNotContains(self.client.get(self.url), 'NON CONFORME')
        self.assertContains(self.client.get(self.url), 'CONFORME')

    def test_expired_maintenance_is_not_compliant(self):
        self._done('maintenance', 400)
        response = self.client.get(self.url)
        self.assertContains(response, 'NON CONFORME')
        self.assertContains(response, 'Visite expirée')

    def test_no_owner_location_or_intervention_data(self):
        self._done('maintenance', 30)
        response = self.client.get(self.url)
        for private in ('Hôtel Confidentiel', '12 avenue Privée', 'Aile Est', 'Extincteur couloir',
                        'Jeanne', 'Martin', 'Rapport confidentiel', 'INT-'):
            self.assertNotContains(response, private)
        self.assertContains(response, 'SN-EXT-001-01-1234')
        self.assertContains(response, '01/03/2024')
        self.assertContains(response, 'Maintenance SA')


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class StructuredAddressTests(TestCase):
    """Adresse d'un lieu en champs séparés (format OpenStreetMap) et lien d'itinéraire du technicien."""

    def setUp(self):
        CustomUser.objects.create_user(username='gestion_adr', password='Password123!', role='manager')
        self.client_obj = Client.objects.create(name="Hôtel Ibis", address="Rue Neuve 1, 1000 Bruxelles, Belgique",
                                                contact_name="Marc", email="ibis@example.be", phone="0",
                                                vat_number="BE0111222333")
        self.http = HttpClient()
        self.http.login(username='gestion_adr', password='Password123!')

    def test_parse_and_format(self):
        from .addresses import parse_address, format_address
        parts = parse_address('Rue de la Loi 12 bte 3, 1000 Bruxelles, Belgique')
        self.assertEqual(parts, {'street': 'Rue de la Loi', 'house_number': '12', 'box': '3',
                                 'postal_code': '1000', 'city': 'Bruxelles', 'country': 'BE'})
        self.assertEqual(format_address(**parts), 'Rue de la Loi 12 bte 3, 1000 Bruxelles, Belgique')
        self.assertEqual(parse_address('Meir 16, 2000 Anvers')['country'], 'BE')
        for text in ('Test', 'rue de la poste 56 1000 Bruxelles', 'rue de la praire 25',
                     '24 rue de la poste 128 à 1000 Bruxelles'):
            self.assertIsNone(parse_address(text), text)

    def test_full_address_and_navigation_link_are_composed(self):
        building = Building.objects.create(client=self.client_obj, name="Hôtel", street="Rue Neuve",
                                           house_number="1", postal_code="1000", city="Bruxelles")
        self.assertEqual(building.address, 'Rue Neuve 1, 1000 Bruxelles, Belgique')
        self.assertTrue(building.is_address_complete)
        self.assertEqual(building.navigation_url,
                         'https://www.google.com/maps/dir/?api=1&destination=Rue+Neuve+1%2C+1000+Bruxelles%2C+Belgique')

    def test_old_free_address_is_kept_and_flagged(self):
        building = Building.objects.create(client=self.client_obj, name="Ancien", address="rue de la praire 25")
        self.assertEqual(building.address, 'rue de la praire 25')
        self.assertFalse(building.is_address_complete)
        response = self.http.get(reverse('building_detail', args=[building.pk]))
        self.assertContains(response, 'Adresse à compléter')

    def test_form_requires_structured_address(self):
        url = reverse('building_create') + f'?client={self.client_obj.pk}'
        response = self.http.post(url, {'name': 'Dépôt', 'street': 'Rue du Port', 'country': 'BE'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Building.objects.filter(name='Dépôt').exists())
        response = self.http.post(url, {'name': 'Dépôt', 'street': 'Rue du Port', 'house_number': '2',
                                        'postal_code': '10A0', 'city': 'Bruxelles', 'country': 'BE'})
        self.assertContains(response, 'Code postal invalide')
        self.http.post(url, {'name': 'Dépôt', 'street': 'Rue du Port', 'house_number': '2', 'box': '4',
                             'postal_code': '1000', 'city': 'Bruxelles', 'country': 'BE',
                             'access_notes': 'Quai de livraison'})
        building = Building.objects.get(name='Dépôt')
        self.assertEqual(building.address, 'Rue du Port 2 bte 4, 1000 Bruxelles, Belgique')
        self.assertEqual(building.access_notes, 'Quai de livraison')

    def test_data_migration_splits_existing_addresses(self):
        import importlib
        from django.apps import apps
        migration = importlib.import_module('inventory.migrations.0005_adresse_structuree_lieu')
        ok = Building.objects.create(client=self.client_obj, name="A", address="Meir 16, 2000 Anvers, Belgique")
        bad = Building.objects.create(client=self.client_obj, name="B", address="24 rue de la poste 128 à 1000 Bruxelles")
        migration.split_addresses(apps, None)
        ok.refresh_from_db()
        bad.refresh_from_db()
        self.assertEqual((ok.street, ok.house_number, ok.postal_code, ok.city, ok.country),
                         ('Meir', '16', '2000', 'Anvers', 'BE'))
        self.assertTrue(ok.is_address_complete)
        self.assertEqual(bad.street, '24 rue de la poste 128 à 1000 Bruxelles')
        self.assertFalse(bad.is_address_complete)
        self.assertEqual(bad.address, '24 rue de la poste 128 à 1000 Bruxelles')

    def test_technician_page_has_navigation_link_and_access_notes(self):
        from maintenance.models import Technician
        building = Building.objects.create(client=self.client_obj, name="Hôtel", street="Rue Neuve",
                                           house_number="1", postal_code="1000", city="Bruxelles",
                                           access_notes="Code porte 1234")
        equipment = Equipment.objects.create(building=building, name="Clim", serial_number="SN-ADR",
                                             equipment_type=EquipmentType.objects.create(name="HVAC-ADR"),
                                             installed_at=date(2024, 1, 1))
        tech_user = CustomUser.objects.create_user(username='tech_adr', password='Password123!', role='technician')
        ticket = MaintenanceTicket.objects.create(
            equipment=equipment, technician=Technician.objects.get(user=tech_user), type='maintenance',
            planned_start=timezone.now(), planned_end=timezone.now() + timedelta(hours=1))
        http = HttpClient()
        http.login(username='tech_adr', password='Password123!')
        response = http.get(reverse('technician_ticket_detail', args=[ticket.pk]))
        self.assertContains(response, building.navigation_url.replace('&', '&amp;'))
        self.assertContains(response, 'Code porte 1234')
        self.assertContains(response, '1000 Bruxelles')

    def test_api_exposes_structured_address(self):
        from rest_framework.test import APIClient
        building = Building.objects.create(client=self.client_obj, name="Hôtel", street="Rue Neuve",
                                           house_number="1", postal_code="1000", city="Bruxelles")
        api = APIClient()
        token = api.post('/api/v1/auth/token/', {'username': 'gestion_adr', 'password': 'Password123!'}).data['access']
        api.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        data = api.get(f'/api/v1/buildings/{building.pk}/').data
        self.assertEqual(data['address'], 'Rue Neuve 1, 1000 Bruxelles, Belgique')
        self.assertEqual((data['street'], data['postal_code'], data['country']), ('Rue Neuve', '1000', 'BE'))
        self.assertTrue(data['is_address_complete'])
        self.assertTrue(data['navigation_url'].startswith('https://www.google.com/maps/dir/?api=1&destination='))


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class InventoryTranslationTests(TestCase):
    """Traduction FR / NL / EN des écrans de l'inventaire (langue du profil de l'utilisateur)."""

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='gestion_i18n', password='Password123!', role='manager')
        self.client_obj = Client.objects.create(name="Hôtel Ibis", address="Rue Neuve 1, 1000 Bruxelles",
                                                contact_name="Marc", email="ibis@example.be")
        self.http = HttpClient()
        self.http.login(username='gestion_i18n', password='Password123!')

    def _check(self, url, expected):
        for language, texts in expected.items():
            self.manager.language = language
            self.manager.save()
            response = self.http.get(url)
            for text in texts:
                self.assertContains(response, text, msg_prefix=f"{language} {url}")

    def test_client_screens(self):
        self._check(reverse('client_list'), {
            'fr': ('Gestion des Clients', 'Nom du Client'), 'nl': ('Klantenbeheer', 'Naam van de klant'),
            'en': ('Customer management', 'Customer name')})
        self._check(reverse('client_detail', args=[self.client_obj.pk]), {
            'fr': ('Fiche de Contact', 'Lieux associés'), 'nl': ('Contactfiche', 'Gekoppelde locaties'),
            'en': ('Contact details', 'Linked sites')})
        self._check(reverse('client_update', args=[self.client_obj.pk]), {
            'fr': ('Modifier Client', 'Numéro de TVA'), 'nl': ('Klant wijzigen', 'Btw-nummer'),
            'en': ('Edit customer', 'VAT number')})

    def test_building_screens(self):
        building = Building.objects.create(client=self.client_obj, name="Site", street="Rue Neuve",
                                           house_number="1", postal_code="1000", city="Bruxelles")
        self._check(reverse('building_list'), {
            'fr': ('Gestion des lieux', 'Client propriétaire'), 'nl': ('Locatiebeheer', 'Eigenaar (klant)'),
            'en': ('Site management', 'Owner (customer)')})
        self._check(reverse('building_detail', args=[building.pk]), {
            'fr': ('Itinéraire', 'Appareils installés'), 'nl': ('Route', 'Geïnstalleerde toestellen'),
            'en': ('Directions', 'Installed equipment')})
        self._check(reverse('building_update', args=[building.pk]), {
            'fr': ("Adresse d'intervention", 'Belgique'), 'nl': ('Interventieadres', 'België'),
            'en': ('Work site address', 'Belgium')})
        # Enregistré par un utilisateur anglophone : l'adresse complète garde le nom du pays en français.
        self.http.post(reverse('building_update', args=[building.pk]), {
            'name': 'Site', 'street': 'Rue Neuve', 'house_number': '2', 'postal_code': '1000',
            'city': 'Bruxelles', 'country': 'BE'})
        building.refresh_from_db()
        self.assertEqual(building.address, 'Rue Neuve 2, 1000 Bruxelles, Belgique')

    def test_equipment_screens(self):
        building = Building.objects.create(client=self.client_obj, name="Site", address="a")
        eq_type = EquipmentType.objects.create(name="HVAC-i18n")
        equipment = Equipment.objects.create(building=building, name="Clim", equipment_type=eq_type,
                                             serial_number="SN-I18N", installed_at=date(2024, 1, 1))
        self._check(reverse('equipment_list'), {
            'fr': ('Gestion des Équipements', 'Lieu & Client'), 'nl': ('Toestelbeheer', 'Locatie & klant'),
            'en': ('Equipment management', 'Site & customer')})
        self._check(reverse('equipment_detail', args=[equipment.pk]), {
            'fr': ('Caractéristiques', 'Historique Interventions'), 'nl': ('Kenmerken', 'Interventiegeschiedenis'),
            'en': ('Characteristics', 'Work order history')})
        self._check(reverse('equipment_type_list'), {
            'fr': ('Créer Type', 'Gérer Champs'), 'nl': ('Type aanmaken', 'Velden beheren'),
            'en': ('Create type', 'Manage fields')})
        self._check(reverse('equipment_type_detail', args=[eq_type.pk]), {
            'fr': ('Champs actuels',), 'nl': ('Huidige velden',), 'en': ('Current fields',)})


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class ArchiveTests(TestCase):
    """
    Archivage d'un client, d'un lieu ou d'un appareil : rien n'est supprimé, l'historique reste
    consultable, et un élément archivé n'est plus proposé pour une nouvelle intervention.
    """

    def setUp(self):
        CustomUser.objects.create_user(username='mgr_arch', password='pass', role='manager')
        tech_user = CustomUser.objects.create_user(username='tech_arch', password='pass', role='technician')
        self.tech = tech_user.technician_profile
        self.client_obj = Client.objects.create(name='Arch Corp', address='Rue A', contact_name='A', email='a@a.be')
        self.building = Building.objects.create(client=self.client_obj, name='Lieu Arch', address='Rue A')
        self.other_building = Building.objects.create(client=self.client_obj, name='Lieu Arch 2', address='Rue B')
        eq_type = EquipmentType.objects.create(name='Pompe Arch')
        self.equipment = Equipment.objects.create(
            building=self.building, name='Pompe A1', equipment_type=eq_type, serial_number='SN-A1', installed_at='2024-01-01',
        )
        self.other_equipment = Equipment.objects.create(
            building=self.other_building, name='Pompe A2', equipment_type=eq_type, serial_number='SN-A2', installed_at='2024-01-01',
        )
        self.http = HttpClient()
        self.http.login(username='mgr_arch', password='pass')

    def make_ticket(self, status_code, equipment=None):
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=equipment or self.equipment, technician=self.tech,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1),
            intervention_report='Rapport conservé',
        )
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(status=status_code)
        return ticket

    def refresh(self):
        for obj in (self.client_obj, self.building, self.other_building, self.equipment, self.other_equipment):
            obj.refresh_from_db()

    def test_archive_client_cascades_and_keeps_history(self):
        done = self.make_ticket('done')
        response = self.http.post(reverse('client_archive', args=[self.client_obj.pk]), follow=True)
        self.assertContains(response, 'archivé')
        self.refresh()
        self.assertEqual(
            [o.is_active for o in (self.client_obj, self.building, self.other_building, self.equipment, self.other_equipment)],
            [False] * 5,
        )
        # Rien n'est supprimé, l'intervention garde son rapport et reste consultable.
        done.refresh_from_db()
        self.assertEqual(done.intervention_report, 'Rapport conservé')
        self.assertEqual(self.http.get(reverse('ticket_detail', args=[done.pk])).status_code, 200)
        self.assertEqual(self.http.get(reverse('equipment_detail', args=[self.equipment.pk])).status_code, 200)

    def test_archive_building_cascades_to_its_equipments_only(self):
        self.http.post(reverse('building_archive', args=[self.building.pk]))
        self.refresh()
        self.assertEqual(
            (self.client_obj.is_active, self.building.is_active, self.equipment.is_active,
             self.other_building.is_active, self.other_equipment.is_active),
            (True, False, False, True, True),
        )

    def test_archive_refused_with_open_ticket(self):
        for status_code in ('pending', 'planned', 'in_progress'):
            ticket = self.make_ticket(status_code)
            for name, obj in (('client_archive', self.client_obj), ('building_archive', self.building),
                              ('equipment_archive', self.equipment)):
                with self.subTest(status=status_code, level=name):
                    response = self.http.post(reverse(name, args=[obj.pk]), follow=True)
                    self.assertContains(response, 'Archivage impossible')
                    self.refresh()
                    self.assertTrue(all(o.is_active for o in (self.client_obj, self.building, self.equipment)))
            MaintenanceTicket.objects.filter(pk=ticket.pk).delete()

    def test_closed_tickets_do_not_block_archive(self):
        for status_code in ('done', 'to_reschedule', 'canceled'):
            self.make_ticket(status_code)
        self.http.post(reverse('equipment_archive', args=[self.equipment.pk]))
        self.equipment.refresh_from_db()
        self.assertFalse(self.equipment.is_active)

    def test_restore_requires_active_parent_and_is_not_cascading(self):
        self.http.post(reverse('client_archive', args=[self.client_obj.pk]))
        response = self.http.post(reverse('equipment_restore', args=[self.equipment.pk]), follow=True)
        self.assertContains(response, 'Réactivez d&#x27;abord le lieu')
        response = self.http.post(reverse('building_restore', args=[self.building.pk]), follow=True)
        self.assertContains(response, 'Réactivez d&#x27;abord le client')

        self.http.post(reverse('client_restore', args=[self.client_obj.pk]))
        self.http.post(reverse('building_restore', args=[self.building.pk]))
        self.http.post(reverse('equipment_restore', args=[self.equipment.pk]))
        self.refresh()
        self.assertEqual(
            (self.client_obj.is_active, self.building.is_active, self.equipment.is_active,
             self.other_building.is_active, self.other_equipment.is_active),
            (True, True, True, False, False),
        )

    def test_archive_requires_post(self):
        self.assertEqual(self.http.get(reverse('client_archive', args=[self.client_obj.pk])).status_code, 405)
        self.client_obj.refresh_from_db()
        self.assertTrue(self.client_obj.is_active)

    def test_lists_hide_archived_by_default(self):
        # follow : le message « Pompe A1 archivé » est affiché ici, pas sur la liste.
        self.http.post(reverse('equipment_archive', args=[self.equipment.pk]), follow=True)
        url = reverse('equipment_list')
        self.assertNotContains(self.http.get(url), 'Pompe A1')
        self.assertContains(self.http.get(url, {'archived': '1'}), 'Pompe A1')
        self.assertNotContains(self.http.get(url, {'archived': '1'}), 'Pompe A2')
        everything = self.http.get(url, {'archived': 'all'})
        self.assertContains(everything, 'Pompe A1')
        self.assertContains(everything, 'Pompe A2')

    def test_no_creation_under_archived_parent(self):
        self.http.post(reverse('building_archive', args=[self.building.pk]))
        response = self.http.get(reverse('equipment_create'), {'building': self.building.pk})
        self.assertRedirects(response, reverse('building_detail', args=[self.building.pk]))
        self.http.post(reverse('client_archive', args=[self.client_obj.pk]))
        response = self.http.get(reverse('building_create'), {'client': self.client_obj.pk})
        self.assertRedirects(response, reverse('client_detail', args=[self.client_obj.pk]))

    def test_archived_items_not_offered_for_new_ticket(self):
        self.http.post(reverse('building_archive', args=[self.building.pk]))
        buildings = self.http.get(reverse('api_get_buildings'), {'client_id': self.client_obj.pk}).json()
        self.assertEqual([b['name'] for b in buildings], ['Lieu Arch 2'])
        equipments = self.http.get(reverse('api_get_equipments'), {'building_id': self.building.pk}).json()
        self.assertEqual(equipments, [])

        from maintenance.forms import MaintenanceTicketForm
        form = MaintenanceTicketForm(data={
            'client': self.client_obj.pk, 'building': self.building.pk, 'equipment': self.equipment.pk,
            'type': 'maintenance', 'description': 'Test', 'planned_date': '2030-01-02',
            'start_time_slot': '08:00', 'duration_seconds': 3600,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('equipment', form.errors)

        self.http.post(reverse('client_archive', args=[self.client_obj.pk]))
        self.assertNotIn(self.client_obj, MaintenanceTicketForm().fields['client'].queryset)

    def test_archive_screens_in_dutch(self):
        manager = CustomUser.objects.get(username='mgr_arch')
        manager.language = 'nl'
        manager.save()
        detail = self.http.get(reverse('client_detail', args=[self.client_obj.pk]))
        self.assertContains(detail, 'Archiveren')
        self.assertContains(detail, 'Deze klant, al zijn locaties en al zijn toestellen archiveren?')
        response = self.http.post(reverse('equipment_archive', args=[self.equipment.pk]), follow=True)
        self.assertContains(response, 'Pompe A1 gearchiveerd.')
        self.assertContains(response, 'Heractiveren')
        listing = self.http.get(reverse('equipment_list'), {'archived': '1'})
        self.assertContains(listing, 'Gearchiveerd')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LeadProspectClientTests(TestCase):
    """Lead → prospect → client : un seul enregistrement, numéro client donné seulement au passage en client."""

    def setUp(self):
        CustomUser.objects.create_user(username='gestion_lead', password='Password123!', role='manager')
        self.http = HttpClient()
        self.http.login(username='gestion_lead', password='Password123!')

    def test_numbers_follow_only_clients(self):
        from .services import make_client, make_prospect
        first = Client.objects.create(name="A", address="x", contact_name="x", email="a@a.be")
        lead = Client.objects.create(name="B", status='lead')
        self.assertIsNone(lead.number)
        self.assertEqual(lead.reference, "")
        make_prospect(lead)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'prospect')
        self.assertIsNone(lead.number)
        promoted = make_client(lead)
        self.assertEqual(promoted.status, 'client')
        self.assertEqual(promoted.number, first.number + 1)
        self.assertEqual(promoted.reference, f"CL-{first.number + 1:04d}")
        # Une seule fois : un client le reste et garde son numéro.
        self.assertEqual(make_client(promoted).number, promoted.number)
        make_prospect(promoted)
        promoted.refresh_from_db()
        self.assertEqual(promoted.status, 'client')

    def test_reference_grows_beyond_four_digits(self):
        self.assertEqual(Client(name="x", number=12345).reference, "CL-12345")

    def test_lead_creation_needs_only_a_name(self):
        response = self.http.post(reverse('lead_create'), {'name': "Magasin D", 'phone': "0470 00 00 00",
                                                            'source': "phone"})
        lead = Client.objects.get(name="Magasin D")
        self.assertRedirects(response, reverse('client_detail', args=[lead.pk]))
        self.assertEqual(lead.status, 'lead')
        self.assertIsNone(lead.number)
        self.assertEqual(lead.get_source_display(), "Appel téléphonique")

    def test_direct_client_requires_contact_and_gets_number(self):
        response = self.http.post(reverse('client_create'), {'name': "Sans adresse"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Client.objects.filter(name="Sans adresse").exists())
        self.http.post(reverse('client_create'), {'name': "Direct", 'address': "Rue 1", 'contact_name': "C",
                                                  'email': "d@d.be"})
        self.assertIsNotNone(Client.objects.get(name="Direct").number)

    def test_lists_are_split_by_status(self):
        Client.objects.create(name="Vrai client", address="x", contact_name="x", email="c@c.be")
        Client.objects.create(name="Juste un lead", status='lead')
        clients = self.http.get(reverse('client_list')).content.decode()
        leads = self.http.get(reverse('lead_list')).content.decode()
        self.assertIn("Vrai client", clients)
        self.assertNotIn("Juste un lead", clients)
        self.assertIn("Juste un lead", leads)
        self.assertNotIn("Vrai client", leads)

    def test_manual_transitions(self):
        lead = Client.objects.create(name="L", status='lead')
        self.http.post(reverse('client_status', args=[lead.pk, 'abandoned']))
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'abandoned')
        self.http.post(reverse('client_status', args=[lead.pk, 'lead']))
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'lead')
        # Jamais client à la main.
        self.http.post(reverse('client_status', args=[lead.pk, 'client']))
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'lead')
        self.assertIsNone(lead.number)
        page = self.http.get(reverse('client_detail', args=[lead.pk])).content.decode()
        self.assertIn("Passer en prospect", page)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DuplicateNameTests(TestCase):
    """Nom normalisé : un lead ou un client qui existe déjà est signalé avant de créer un doublon."""

    def setUp(self):
        CustomUser.objects.create_user(username='gestion_dup', password='Password123!', role='manager')
        self.http = HttpClient()
        self.http.login(username='gestion_dup', password='Password123!')
        self.existing = Client.objects.create(name="Résidence Les Tilleuls (ACP)", status='prospect')

    def test_normalize_name(self):
        from .models import normalize_name
        self.assertEqual(normalize_name("Résidence Les Tilleuls (ACP)"), "residence les tilleuls")
        self.assertEqual(normalize_name("JANSSEN  s.a."), normalize_name("Janssen SA"))
        self.assertEqual(normalize_name("SA"), "sa")
        self.assertEqual(self.existing.name_key, "residence les tilleuls")

    def test_duplicate_is_flagged_then_confirmed(self):
        data = {'name': "residence les TILLEULS", 'address': "Rue 1", 'contact_name': "C", 'email': "r@r.be"}
        response = self.http.post(reverse('client_create'), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Une fiche porte déjà ce nom")
        self.assertEqual(Client.objects.count(), 1)
        self.http.post(reverse('client_create'), dict(data, confirm_duplicate='1'))
        self.assertEqual(Client.objects.count(), 2)

    def test_lead_duplicate_is_flagged(self):
        response = self.http.post(reverse('lead_create'), {'name': "Residence les Tilleuls"})
        self.assertContains(response, "Une fiche porte déjà ce nom")
        self.assertEqual(Client.objects.count(), 1)

    def test_editing_is_not_blocked(self):
        Client.objects.create(name="Tilleuls bis", status='lead')
        other = Client.objects.create(name="Residence les tilleuls", status='lead')
        response = self.http.post(reverse('client_update', args=[other.pk]), {'name': "Résidence Les Tilleuls"})
        self.assertEqual(response.status_code, 302)
