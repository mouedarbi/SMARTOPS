"""
Tests des hooks des modules : événements des tickets et veto (actions sur les tickets, suppressions).
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventory.models import Building, Client
from maintenance.models import MaintenanceTicket
from maintenance.team import TeamError, close_team_ticket, finish_work, set_team, start_work

from .testing import FakeModuleMixin, hookimpl


class RecordingModule:
    """Faux module : note les événements reçus."""

    def __init__(self):
        self.events = []

    @hookimpl
    def on_ticket_created(self, ticket):
        self.events.append(('created', ticket.pk))

    @hookimpl
    def on_ticket_status_change(self, ticket, old_status, new_status):
        self.events.append(('status', old_status, new_status))

    @hookimpl
    def on_work_period(self, period, event):
        self.events.append(('period', event, period.member.technician_id))


class BlockingModule:
    """Faux module : bloque les actions et suppressions listées dans `blocked`."""

    def __init__(self, *blocked):
        self.blocked = set(blocked)
        self.calls = []

    @hookimpl
    def validate_ticket_action(self, ticket, action, user, details):
        self.calls.append((action, details))
        if action in self.blocked:
            return [f"Bloqué par le module ({action})."]

    @hookimpl
    def deletion_blockers(self, obj, action):
        if action in self.blocked:
            return [f"{obj} est utilisé par le module ({action})."]


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ModuleEventsAndVetoTestCase(FakeModuleMixin, TestCase):

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_ev', password='x', role='manager')
        self.admin = CustomUser.objects.create_user(username='admin_ev', password='x', role='admin',
                                                    is_superuser=True, is_staff=True)
        self.tech_user = CustomUser.objects.create_user(username='tech_ev', password='x', role='technician')
        self.tech = self.tech_user.technician_profile
        self.mate = CustomUser.objects.create_user(username='tech_ev2', password='x', role='technician').technician_profile
        self.customer = Client.objects.create(name='Client Ev', address='1 rue')
        self.site = Building.objects.create(client=self.customer, name='Site Ev')
        self.start = timezone.now() + timedelta(days=1)

    def _ticket(self, **extra):
        data = dict(building=self.site, technician=self.tech, planned_start=self.start,
                    planned_end=self.start + timedelta(hours=1))
        data.update(extra)
        return MaintenanceTicket.objects.create(**data)

    # --- Événements ---

    def test_created_and_status_change_after_commit(self):
        module = self.register_module(RecordingModule())
        with self.captureOnCommitCallbacks(execute=True):
            ticket = self._ticket()
        with self.captureOnCommitCallbacks(execute=True):
            ticket.description = 'sans changement de statut'
            ticket.save()
        with self.captureOnCommitCallbacks(execute=True):
            ticket.status = 'in_progress'
            ticket.save()
        self.assertEqual(module.events, [('created', ticket.pk), ('status', 'planned', 'in_progress')])

    def test_work_period_events(self):
        module = self.register_module(RecordingModule())
        ticket = self._ticket(technician=None, kind='team')
        set_team(ticket, [self.tech, self.mate])
        with self.captureOnCommitCallbacks(execute=True):
            start_work(ticket, self.tech)
        with self.captureOnCommitCallbacks(execute=True):
            finish_work(ticket, self.tech)
        periods = [event for event in module.events if event[0] == 'period']
        self.assertEqual(periods, [('period', 'started', self.tech.pk), ('period', 'ended', self.tech.pk)])

    # --- Veto sur les actions ---

    def test_start_is_blocked_everywhere(self):
        self.register_module(BlockingModule('start'))
        ticket = self._ticket()
        self.client.force_login(self.tech_user)
        self.client.post(reverse('start_intervention', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'planned')
        api = APIClient()
        api.force_authenticate(self.tech_user)
        response = api.post(f'/api/v1/tickets/{ticket.pk}/start/', {}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertIn('Bloqué par le module', response.json()['detail'])
        team = self._ticket(technician=None, kind='team')
        set_team(team, [self.tech])
        with self.assertRaisesMessage(TeamError, 'Bloqué par le module (start).'):
            start_work(team, self.tech)

    def test_close_is_blocked_with_final_status(self):
        module = self.register_module(BlockingModule('close'))
        ticket = self._ticket(status='in_progress', effective_start=timezone.now() - timedelta(hours=1))
        self.client.force_login(self.tech_user)
        response = self.client.post(reverse('stop_intervention', args=[ticket.pk]),
                                    {'intervention_report': 'Fait.', 'final_status': 'done'})
        self.assertContains(response, 'Bloqué par le module (close).')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'in_progress')
        self.assertIn(('close', {'final_status': 'done'}), module.calls)
        api = APIClient()
        api.force_authenticate(self.tech_user)
        response = api.post(f'/api/v1/tickets/{ticket.pk}/stop/', {'intervention_report': 'Fait.'}, format='json')
        self.assertEqual(response.status_code, 409)
        team = self._ticket(technician=None, kind='team')
        set_team(team, [self.tech])
        start_work(team, self.tech, now=timezone.now() - timedelta(minutes=30))
        finish_work(team, self.tech)
        with self.assertRaisesMessage(TeamError, 'Bloqué par le module (close).'):
            close_team_ticket(team, 'done', 'Fait.', user=self.manager)

    def test_cancel_and_assign_are_blocked(self):
        self.register_module(BlockingModule('cancel', 'assign'))
        ticket = self._ticket(technician=None)
        self.client.force_login(self.manager)
        self.client.post(reverse('ticket_cancel', args=[ticket.pk]), {'report': 'Le client a annulé.'})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'pending')
        response = self.client.post(reverse('ticket_create'), {
            'client': self.customer.pk, 'building': self.site.pk, 'equipment': '', 'technician': self.tech.pk,
            'type': 'repair', 'planned_date': '2026-12-23', 'start_time_slot': '09:00', 'duration_seconds': 3600,
            'description': 'x'})
        self.assertContains(response, 'Bloqué par le module (assign).')
        self.assertEqual(MaintenanceTicket.objects.count(), 1)
        api = APIClient()
        api.force_authenticate(self.manager)
        response = api.patch(f'/api/v1/tickets/{ticket.pk}/', {'technician': self.tech.pk}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_nothing_blocked_without_module(self):
        ticket = self._ticket()
        self.client.force_login(self.tech_user)
        self.client.post(reverse('start_intervention', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'in_progress')

    # --- Veto sur les suppressions ---

    def test_archive_and_delete_are_blocked(self):
        self.register_module(BlockingModule('archive', 'delete', 'deactivate'))
        self.client.force_login(self.manager)
        response = self.client.post(reverse('building_archive', args=[self.site.pk]), follow=True)
        self.assertContains(response, 'est utilisé par le module (archive).')
        self.site.refresh_from_db()
        self.assertTrue(self.site.is_active)
        api = APIClient()
        api.force_authenticate(self.manager)
        self.assertEqual(api.post(f'/api/v1/buildings/{self.site.pk}/archive/').status_code, 409)
        empty_client = Client.objects.create(name='Vide', address='x')
        response = api.delete(f'/api/v1/clients/{empty_client.pk}/')
        self.assertEqual(response.status_code, 409)
        self.assertIn('utilisé par le module (delete)', response.json()['detail'])
        ticket = self._ticket(technician=None)
        self.client.force_login(self.admin)
        self.client.post(reverse('ticket_delete', args=[ticket.pk]))
        self.assertTrue(MaintenanceTicket.objects.filter(pk=ticket.pk).exists())
        self.client.post(reverse('user_delete', args=[self.mate.user.pk]))
        self.mate.user.refresh_from_db()
        self.assertFalse(self.mate.user.is_deleted)
        self.mate.user.is_active = False
        with self.assertRaises(ValidationError):
            self.mate.user.full_clean()
