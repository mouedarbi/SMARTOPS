"""
Fichier : tests_assignable.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Description : Un profil Technicien n'est actif que pour un intervenant terrain en service ; seuls ces profils
              sont assignables (formulaire d'intervention, équipe, API). Migration 0014 : les profils actifs
              hors de cette règle sont désactivés.
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.forms import MaintenanceTicketForm
from maintenance.models import MaintenanceTicket, Technician

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])


def worker(username):
    """Intervenant terrain en service : son profil Technicien est créé actif."""
    user = CustomUser.objects.create_user(username=username, password='pass', role=None, is_field_worker=True)
    return Technician.objects.get(user=user)


def forced_active(technician):
    """Profil remis actif sans passer par la validation (état laissé par une version antérieure)."""
    Technician.objects.filter(pk=technician.pk).update(is_active=True)
    return Technician.objects.get(pk=technician.pk)


@override_settings(**FAST)
class AssignableTechnicianTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='as_root', email='r@example.com', password='pass')
        self.working = worker('as_working')
        # Ancien intervenant terrain : profil désactivé par le signal quand le statut est retiré.
        self.former = worker('as_former')
        self.former.user.is_field_worker = False
        self.former.user.save()
        self.disabled = worker('as_disabled')
        self.disabled.user.is_active = False
        self.disabled.user.save()
        self.deleted = worker('as_deleted')
        self.deleted.user.soft_delete()
        # Supprimé mais resté actif : état possible pour un compte supprimé avant que la suppression le désactive.
        CustomUser.objects.filter(pk=self.deleted.user_id).update(is_active=True)
        self.deleted.user.refresh_from_db()
        client = Client.objects.create(name='As Corp', address='Rue A', contact_name='A', email='a@a.be')
        self.building = Building.objects.create(client=client, name='Lieu A', address='Rue A')
        self.equipment = Equipment.objects.create(
            building=self.building, name='Pompe A', equipment_type=EquipmentType.objects.create(name='Pompe'),
            serial_number='SN-AS', installed_at='2024-01-01')

    def test_signal_leaves_only_the_working_technician_active(self):
        self.assertEqual(set(Technician.objects.filter(is_active=True).values_list('user__username', flat=True)),
                         {'as_working'})

    def test_profile_cannot_be_activated_without_field_worker_status(self):
        for technician in (self.former, self.disabled, self.deleted):
            with self.subTest(user=technician.user.username):
                technician.refresh_from_db()
                technician.is_active = True
                with self.assertRaises(ValidationError) as raised:
                    technician.full_clean()
                self.assertIn('is_active', raised.exception.message_dict)
        self.working.full_clean()  # intervenant terrain en service : accepté

    def test_profile_screen_refuses_with_a_message(self):
        self.client.force_login(self.root)
        url = f"{reverse('technician_detail', args=[self.former.pk])}?tab=profil"
        response = self.client.post(url, {'is_active': 'on', 'specialties_str': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="technician-active-error"')
        self.assertContains(response, 'Intervenant terrain')
        self.former.refresh_from_db()
        self.assertFalse(self.former.is_active)
        # Intervenant terrain en service : désactivé puis réactivé à la main.
        url = f"{reverse('technician_detail', args=[self.working.pk])}?tab=profil"
        self.assertEqual(self.client.post(url, {'specialties_str': ''}).status_code, 302)
        self.working.refresh_from_db()
        self.assertFalse(self.working.is_active)
        response = self.client.post(url, {'is_active': 'on', 'specialties_str': ''})
        self.assertEqual(response.status_code, 302)
        self.assertNotContains(self.client.get(url), 'id="technician-active-error"')
        self.working.refresh_from_db()
        self.assertTrue(self.working.is_active)

    def test_ticket_form_offers_only_assignable_technicians(self):
        rogue = [forced_active(t) for t in (self.former, self.disabled, self.deleted)]
        form = MaintenanceTicketForm()
        for name in ('technician', 'team'):
            with self.subTest(field=name):
                offered = set(form.fields[name].queryset)
                self.assertIn(self.working, offered)
                for technician in rogue:
                    self.assertNotIn(technician, offered)

    def test_already_assigned_technician_stays_displayed(self):
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.working,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1))
        self.working.user.is_field_worker = False
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(status='done')
        self.working.user.save()
        self.assertIn(self.working, set(MaintenanceTicketForm(instance=ticket).fields['technician'].queryset))

    def test_api_lists_and_assigns_only_assignable_technicians(self):
        rogue = forced_active(self.former)
        api = APIClient()
        api.force_authenticate(self.root)
        listed = {row['id'] for row in api.get('/api/v1/technicians/').data['results']}
        self.assertEqual(listed, {self.working.pk})
        now = timezone.now()
        payload = {'equipment': self.equipment.pk, 'type': 'repair',
                   'planned_start': (now + timedelta(hours=2)).isoformat(),
                   'planned_end': (now + timedelta(hours=3)).isoformat()}
        # Un ticket est créé sans technicien, puis assigné par une modification.
        created = api.post('/api/v1/tickets/', payload)
        self.assertEqual(created.status_code, 201, created.data)
        url = f"/api/v1/tickets/{created.data['id']}/"
        refused = api.patch(url, {'technician': rogue.pk})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual([str(e) for e in refused.data['technician']], ["Ce technicien n'est plus actif."])
        self.assertIsNone(MaintenanceTicket.objects.get(pk=created.data['id']).technician_id)
        accepted = api.patch(url, {'technician': self.working.pk})
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertEqual(MaintenanceTicket.objects.get(pk=created.data['id']).technician_id, self.working.pk)


class ActiveProfilesMigrationTestCase(TransactionTestCase):
    """Migration 0014 : les profils actifs hors de la règle sont désactivés ; les autres ne changent pas."""

    BEFORE = ('maintenance', '0013_technicien_intervenant_terrain')
    MIGRATION = ('maintenance', '0014_profils_techniciens_actifs')

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])

    def test_forward_deactivates_profiles_without_field_worker(self):
        working = worker('mg_working')
        rogue = [worker(name) for name in ('mg_former', 'mg_disabled', 'mg_deleted')]
        CustomUser.objects.filter(username='mg_former').update(is_field_worker=False)
        CustomUser.objects.filter(username='mg_disabled').update(is_active=False)
        CustomUser.objects.filter(username='mg_deleted').update(is_deleted=True, deleted_at=timezone.now())
        manual = worker('mg_manual')
        Technician.objects.filter(pk=manual.pk).update(is_active=False)
        self.migrate(self.BEFORE)
        self.assertEqual(Technician.objects.filter(pk__in=[t.pk for t in rogue], is_active=True).count(), 3)
        self.migrate(self.MIGRATION)
        self.assertEqual(set(Technician.objects.filter(is_active=True).values_list('pk', flat=True)), {working.pk})
        self.assertEqual(Technician.objects.filter(pk__in=[t.pk for t in rogue]).count(), 3)  # jamais supprimés
        self.assertFalse(Technician.objects.get(pk=manual.pk).is_active)
