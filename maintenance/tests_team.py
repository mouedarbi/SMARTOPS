"""
Fichier : tests_team.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Tests des interventions d'équipe : création, calendriers, conflits, sessions
              (démarrer, pause, reprendre, arrêter), heures déclarées et clôture.
"""

from datetime import date, timedelta

from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.calendars import assignment_events, get_technician_calendar
from maintenance.models import MaintenanceTicket, TeamMember, TicketComment, WorkPeriod
from maintenance.team import (
    FINISHED, PAUSED, WORKING, TeamError, close_team_ticket, declare_end, finish_work, member_state, pause_work,
    set_team, start_work,
)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TeamTicketTestCase(TestCase):
    """Intervention d'équipe : plusieurs techniciens, une session chacun."""

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_eq', password='Password123!', role='manager')
        self.users = [
            CustomUser.objects.create_user(username=f'tech_eq{i}', password='Password123!', role='technician',
                                           first_name=f'Tech{i}', last_name='Equipe')
            for i in range(3)
        ]
        self.techs = [user.technician_profile for user in self.users]
        client = Client.objects.create(name='Client Eq', address='1 rue Eq')
        self.building = Building.objects.create(client=client, name='Chantier Eq', address='1 rue Eq')
        self.client_obj = client
        self.equipment = Equipment.objects.create(
            building=self.building, name='Traversées étage 1', equipment_type=EquipmentType.objects.create(name='Calfeutrage'),
            serial_number='CF-1', installed_at=date(2025, 1, 1),
        )
        # Créneau de la journée en cours : les heures déclarées doivent avoir moins de 7 jours.
        today = timezone.localtime().replace(hour=8, minute=0, second=0, microsecond=0)
        self.start = today - timedelta(days=1)
        self.http = HttpClient()
        self.http.login(username='chef_eq', password='Password123!')

    def _team_ticket(self, technicians, **extra):
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, type='maintenance', kind='team',
            planned_start=self.start, planned_end=self.start + timedelta(hours=8), **extra,
        )
        set_team(ticket, technicians)
        ticket.refresh_from_db()
        return ticket

    def _copy_calendars(self, ticket):
        return set(assignment_events(ticket).values_list('calendar_id', flat=True))

    # --- Création et planning -------------------------------------------------------------

    def test_form_creates_team_ticket_with_a_calendar_copy_each(self):
        """Le formulaire crée une intervention d'équipe « Planifié », sans technicien unique, dans le calendrier de chacun."""
        response = self.http.post(reverse('ticket_create'), {
            'client': self.client_obj.id, 'building': self.building.id, 'equipment': self.equipment.id,
            'kind': 'team', 'team': [self.techs[0].pk, self.techs[1].pk], 'technician': self.techs[2].pk,
            'type': 'maintenance', 'planned_date': (self.start + timedelta(days=10)).strftime('%Y-%m-%d'),
            'start_time_slot': '08:00', 'duration_seconds': 28800, 'description': 'Calfeutrage étage 1.',
        })
        self.assertEqual(response.status_code, 302)
        ticket = MaintenanceTicket.objects.get()
        self.assertEqual((ticket.kind, ticket.technician, ticket.status), ('team', None, 'planned'))
        self.assertEqual(set(ticket.members.values_list('technician_id', flat=True)), {self.techs[0].pk, self.techs[1].pk})
        self.assertEqual(self._copy_calendars(ticket), {
            get_technician_calendar(self.techs[0]).pk, get_technician_calendar(self.techs[1]).pk})

    def test_team_without_members_is_pending(self):
        """Équipe vide : « En attente », comme un ticket sans technicien."""
        ticket = self._team_ticket([])
        self.assertEqual(ticket.status, 'pending')

    def test_removing_a_member_removes_his_calendar_copy(self):
        """Retirer un technicien de l'équipe supprime l'événement de son calendrier."""
        ticket = self._team_ticket(self.techs[:2])
        set_team(ticket, [self.techs[0]])
        self.assertEqual(self._copy_calendars(ticket), {get_technician_calendar(self.techs[0]).pk})
        set_team(ticket, [])
        ticket.refresh_from_db()
        self.assertEqual((self._copy_calendars(ticket), ticket.status), (set(), 'pending'))

    def test_form_refuses_a_busy_team_member(self):
        """Conflit de planning vérifié pour chaque technicien de l'équipe."""
        busy = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.techs[1],
            planned_start=self.start + timedelta(days=10, hours=2), planned_end=self.start + timedelta(days=10, hours=3),
        )
        response = self.http.post(reverse('ticket_create'), {
            'client': self.client_obj.id, 'building': self.building.id, 'equipment': self.equipment.id,
            'kind': 'team', 'team': [self.techs[0].pk, self.techs[1].pk],
            'type': 'maintenance', 'planned_date': (self.start + timedelta(days=10)).strftime('%Y-%m-%d'),
            'start_time_slot': '08:00', 'duration_seconds': 28800, 'description': 'Calfeutrage.',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"#{busy.pk}")
        self.assertEqual(MaintenanceTicket.objects.count(), 1)

    def test_team_ticket_counts_for_member_filters_and_open_tickets(self):
        """Filtre « technicien » de la liste et interventions ouvertes d'un compte : l'équipe compte."""
        ticket = self._team_ticket(self.techs[:2])
        response = self.http.get(reverse('ticket_list'), {'tab': 'toutes', 'technician': self.techs[1].pk})
        self.assertEqual([t.pk for t in response.context['tickets']], [ticket.pk])
        self.assertEqual(self.users[1].open_ticket_count(), 1)
        self.assertEqual(self.users[2].open_ticket_count(), 0)

    # --- Sessions ---------------------------------------------------------------------------

    def test_sessions_pause_finish_and_close(self):
        """Premier démarrage = en cours ; chacun arrête sa session ; clôture quand plus personne n'est là."""
        ticket = self._team_ticket(self.techs[:2])
        t0 = self.start
        start_work(ticket, self.techs[0], now=t0)
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.effective_start), ('in_progress', t0))

        start_work(ticket, self.techs[1], now=t0 + timedelta(minutes=40))
        pause_work(ticket, self.techs[1], now=t0 + timedelta(hours=4))
        member = ticket.members.get(technician=self.techs[1])
        self.assertEqual(member_state(member), PAUSED)
        start_work(ticket, self.techs[1], now=t0 + timedelta(hours=4, minutes=30))
        self.assertEqual(member.periods.count(), 2)

        self.assertFalse(finish_work(ticket, self.techs[0], comment="Traversées 1 à 6.", now=t0 + timedelta(hours=7)))
        with self.assertRaises(TeamError):
            close_team_ticket(ticket, 'done', 'Fini.')
        self.assertTrue(finish_work(ticket, self.techs[1], now=t0 + timedelta(hours=8)))

        close_team_ticket(ticket, 'done', 'Étage 1 calfeutré.')
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.effective_end), ('done', t0 + timedelta(hours=8)))
        self.assertEqual(TicketComment.objects.get().text, "Traversées 1 à 6.")

    def test_each_calendar_copy_shows_the_member_hours(self):
        """La copie dans le calendrier de chaque technicien montre ses propres heures."""
        ticket = self._team_ticket(self.techs[:2])
        start_work(ticket, self.techs[0], now=self.start)
        start_work(ticket, self.techs[1], now=self.start + timedelta(minutes=40))
        finish_work(ticket, self.techs[1], now=self.start + timedelta(hours=3))
        copy = assignment_events(ticket).get(calendar=get_technician_calendar(self.techs[1]))
        self.assertEqual((copy.start, copy.end), (self.start + timedelta(minutes=40), self.start + timedelta(hours=3)))

    def test_paused_member_blocks_the_closure(self):
        """Un technicien en pause est encore présent : la clôture attend."""
        ticket = self._team_ticket(self.techs[:2])
        start_work(ticket, self.techs[0], now=self.start)
        start_work(ticket, self.techs[1], now=self.start)
        pause_work(ticket, self.techs[1], now=self.start + timedelta(hours=1))
        self.assertFalse(finish_work(ticket, self.techs[0], now=self.start + timedelta(hours=2)))

    def test_declared_start_is_marked_and_bounded(self):
        """Heure d'arrivée saisie après coup : marquée « déclarée » ; dans le futur, refusée."""
        ticket = self._team_ticket(self.techs[:1])
        now = timezone.now()
        with self.assertRaises(TeamError):
            start_work(ticket, self.techs[0], declared=now + timedelta(hours=1), now=now)
        start_work(ticket, self.techs[0], declared=now - timedelta(hours=2), now=now)
        period = WorkPeriod.objects.get()
        self.assertTrue(period.start_declared)
        self.assertEqual(period.started_at, now - timedelta(hours=2))

    def test_one_open_period_at_a_time(self):
        """Une seule période ouverte par technicien, toutes interventions confondues."""
        first = self._team_ticket(self.techs[:1])
        second = self._team_ticket(self.techs[:1])
        start_work(first, self.techs[0], now=self.start)
        with self.assertRaises(TeamError):
            start_work(second, self.techs[0], now=self.start + timedelta(hours=1))
        pause_work(first, self.techs[0], now=self.start + timedelta(hours=1))
        start_work(second, self.techs[0], now=self.start + timedelta(hours=1, minutes=5))

    def test_non_member_cannot_start(self):
        """Un technicien hors de l'équipe ne démarre rien."""
        ticket = self._team_ticket(self.techs[:1])
        with self.assertRaises(TeamError):
            start_work(ticket, self.techs[2])

    def test_manager_declares_forgotten_end_then_closes(self):
        """Oubli d'arrêt : le gestionnaire déclare l'heure de départ, marquée avec son auteur, puis clôture."""
        ticket = self._team_ticket(self.techs[:1])
        now = timezone.now()
        start_work(ticket, self.techs[0], now=now - timedelta(hours=6))
        declare_end(ticket, self.techs[0], now - timedelta(hours=1), self.manager, now=now)
        period = WorkPeriod.objects.get()
        self.assertEqual((period.end_declared, period.ended_by, period.ended_at), (True, self.manager, now - timedelta(hours=1)))
        self.assertEqual(member_state(ticket.members.get()), FINISHED)
        close_team_ticket(ticket, 'done', 'Fini.')
        ticket.refresh_from_db()
        self.assertEqual(ticket.effective_end, now - timedelta(hours=1))

    def test_reschedule_creates_a_pending_team_follow_up(self):
        """À replanifier : ticket de suite d'équipe, en attente de son équipe au dispatching."""
        ticket = self._team_ticket(self.techs[:2])
        start_work(ticket, self.techs[0], now=self.start)
        finish_work(ticket, self.techs[0], now=self.start + timedelta(hours=8))
        follow_up = close_team_ticket(ticket, 'to_reschedule', 'Gaines pas posées.')
        self.assertEqual((follow_up.kind, follow_up.status, follow_up.members.count()), ('team', 'pending', 0))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'to_reschedule')

    # --- Écrans -------------------------------------------------------------------------------

    def test_technician_app_start_pause_stop_and_close(self):
        """Application technicien : chaque membre démarre et arrête ; le dernier clôture avec le rapport."""
        ticket = self._team_ticket(self.techs[:2])
        web = [HttpClient(), HttpClient()]
        for i in range(2):
            web[i].login(username=f'tech_eq{i}', password='Password123!')
            self.assertEqual(web[i].get(reverse('technician_ticket_detail', args=[ticket.pk])).status_code, 200)
            web[i].post(reverse('start_intervention', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'in_progress')

        web[0].post(reverse('pause_intervention', args=[ticket.pk]))
        self.assertEqual(member_state(ticket.members.get(technician=self.techs[0])), PAUSED)
        response = web[0].post(reverse('stop_intervention', args=[ticket.pk]), {'comment': 'Côté nord fait.'})
        self.assertEqual(response.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'in_progress')

        # Le dernier présent doit écrire le rapport.
        response = web[1].post(reverse('stop_intervention', args=[ticket.pk]), {'comment': 'Côté sud fait.'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(member_state(ticket.members.get(technician=self.techs[1])), WORKING)
        web[1].post(reverse('stop_intervention', args=[ticket.pk]), {
            'comment': 'Côté sud fait.', 'intervention_report': 'Étage calfeutré.', 'final_status': 'done'})
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.intervention_report), ('done', 'Étage calfeutré.'))
        self.assertEqual(ticket.comments.count(), 2)

    def test_technician_outside_team_gets_404(self):
        """Hors de l'équipe : ni fiche ni démarrage."""
        ticket = self._team_ticket(self.techs[:1])
        web = HttpClient()
        web.login(username='tech_eq2', password='Password123!')
        self.assertEqual(web.get(reverse('technician_ticket_detail', args=[ticket.pk])).status_code, 404)
        self.assertEqual(web.post(reverse('start_intervention', args=[ticket.pk])).status_code, 404)

    def test_manager_page_shows_sessions_and_closes(self):
        """Fiche gestionnaire : sessions et retard affichés ; clôture quand toute l'équipe est partie."""
        ticket = self._team_ticket(self.techs[:2])
        start_work(ticket, self.techs[0], now=self.start + timedelta(minutes=41))
        finish_work(ticket, self.techs[0], now=self.start + timedelta(hours=8))
        response = self.http.get(reverse('ticket_detail', args=[ticket.pk]))
        self.assertContains(response, 'Retard 41 min')
        self.assertTrue(response.context['team_needs_closing'])
        self.http.post(reverse('ticket_detail', args=[ticket.pk]), {
            'action': 'close_team', 'final_status': 'done', 'intervention_report': 'Clôturé par le bureau.'})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'done')

    def test_mobile_api_refuses_team_start(self):
        """API mobile : les sessions d'équipe passent par l'application web pour l'instant (409)."""
        from rest_framework.test import APIClient
        ticket = self._team_ticket(self.techs[:1])
        api = APIClient()
        api.force_authenticate(self.users[0])
        self.assertEqual(api.get(reverse('ticket-detail', args=[ticket.pk])).data['kind'], 'team')
        self.assertEqual(api.post(reverse('ticket-start', args=[ticket.pk])).status_code, 409)
        self.assertFalse(TeamMember.objects.get().periods.exists())


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ResourcePlanningTestCase(TestCase):
    """Planning « ressources » : les interventions de plusieurs techniciens, une ligne chacun."""

    # Mêmes données que les tests d'équipe, sans relancer ces tests.
    setUp = TeamTicketTestCase.setUp
    _team_ticket = TeamTicketTestCase._team_ticket

    def _resource_events(self, technicians, **params):
        query = {'technicians': ','.join(str(t.pk) for t in technicians)}
        query.update(params)
        response = self.http.get(reverse('api_events'), query)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_one_event_per_team_member_with_resource_id(self):
        """Un ticket d'équipe apparaît sur la ligne de chaque membre ; un ticket individuel sur celle de son technicien."""
        team = self._team_ticket(self.techs[:2])
        solo = MaintenanceTicket.objects.create(
            equipment=self.equipment, type='repair', technician=self.techs[2],
            planned_start=self.start, planned_end=self.start + timedelta(hours=2),
        )
        events = self._resource_events(self.techs)
        rows = {(e['extendedProps']['ticketId'], e['extendedProps']['resourceId']) for e in events}
        self.assertEqual(rows, {(team.pk, self.techs[0].pk), (team.pk, self.techs[1].pk), (solo.pk, self.techs[2].pk)})
        self.assertTrue(all(e['extendedProps']['busy'] for e in events))
        self.assertEqual(len({e['id'] for e in events}), 3)

    def test_exclude_and_range(self):
        """`exclude` retire le ticket en cours de dispatching ; start / end limitent à la période affichée."""
        ticket = self._team_ticket(self.techs[:1])
        self.assertEqual(self._resource_events(self.techs[:1], exclude=ticket.pk), [])
        later = (self.start + timedelta(days=5)).isoformat()
        self.assertEqual(self._resource_events(self.techs[:1], start=later,
                                               end=(self.start + timedelta(days=6)).isoformat()), [])
        self.assertEqual(len(self._resource_events(self.techs[:1])), 1)

    def test_finished_intervention_is_shown_but_not_busy(self):
        """Une intervention terminée reste visible, sans rendre le technicien occupé."""
        MaintenanceTicket.objects.create(
            equipment=self.equipment, type='repair', technician=self.techs[0], status='done',
            planned_start=self.start, planned_end=self.start + timedelta(hours=2),
            effective_start=self.start, effective_end=self.start + timedelta(hours=1),
        )
        events = self._resource_events(self.techs[:1])
        self.assertEqual([e['extendedProps']['busy'] for e in events], [False])

    def test_bad_ids_are_ignored(self):
        response = self.http.get(reverse('api_events'), {'technicians': 'abc,,9999'})
        self.assertEqual(response.json(), [])

    def test_form_shows_team_planning(self):
        """Le formulaire charge FullCalendar depuis le Core et la vue « ressources »."""
        html = self.http.get(reverse('ticket_create')).content.decode()
        self.assertIn('id="team-planning-section"', html)
        self.assertIn('maintenance/js/smo-resources.js', html)
        self.assertIn('maintenance/vendor/fullcalendar-5.10.1/main.min.js', html)
        self.assertNotIn('cdn.jsdelivr.net/npm/fullcalendar', html)
