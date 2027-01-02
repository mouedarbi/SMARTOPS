"""Notifications : API interne, fil JSON interrogé par la page, lecture, cloche dans les deux interfaces."""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser

from .interne import notifier
from .models import Notification


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class NotificationTestCase(TestCase):
    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef', password='x', role='manager')
        self.other = CustomUser.objects.create_user(username='autre', password='x', role='manager')

    def test_feed_new_items_and_read(self):
        self.client.force_login(self.manager)
        first = self.client.get(reverse('notifications_feed')).json()
        self.assertEqual((first['unread'], first['last_id'], first['new']), (0, 0, []))
        notifier([self.manager.pk, self.other.pk, None], 'CH-2026-001 › Point 003', body='Thomas : fait',
                 url={self.manager.pk: '/maintenance/tickets/1/#fil-point-3', self.other.pk: '/x/'}, kind='comment')
        self.assertEqual(Notification.objects.count(), 2)
        feed = self.client.get(reverse('notifications_feed')).json()
        self.assertEqual((feed['unread'], feed['new']), (1, []))
        item = feed['latest'][0]
        self.assertEqual((item['title'], item['url']), ('CH-2026-001 › Point 003', '/maintenance/tickets/1/#fil-point-3'))
        # Bulles : seulement ce qui est arrivé après le dernier id vu.
        self.assertEqual(len(self.client.get(reverse('notifications_feed'), {'after': item['id'] - 1}).json()['new']), 1)
        self.assertEqual(self.client.get(reverse('notifications_feed'), {'after': item['id']}).json()['new'], [])
        self.assertEqual(self.client.post(reverse('notifications_read'), {'id': item['id']}).json()['unread'], 0)
        self.assertEqual(Notification.objects.filter(user=self.other, read_at__isnull=True).count(), 1)

    def test_bell_in_both_interfaces_and_login_required(self):
        self.assertEqual(self.client.get(reverse('notifications_feed')).status_code, 302)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse('ticket_list')), 'smo-notif-toggle')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AssignmentNotificationTestCase(TestCase):
    """Intervention assignée (technicien seul, réassignation, équipe) : notification au technicien, dans sa langue."""

    def setUp(self):
        from datetime import date, timedelta
        from django.utils import timezone
        from inventory.models import Building, Client, Equipment, EquipmentType
        self.users = [CustomUser.objects.create_user(username=f'tech_n{i}', password='x', role='technician',
                                                     language=lang) for i, lang in enumerate(('fr', 'nl', 'en'))]
        owner = Client.objects.create(name='Client N', address='1 rue N')
        building = Building.objects.create(client=owner, name='Site N', address='1 rue N')
        self.equipment = Equipment.objects.create(building=building, name='Porte', serial_number='N-1',
                                                  equipment_type=EquipmentType.objects.create(name='Portes'),
                                                  installed_at=date(2025, 1, 1))
        self.start = timezone.now() + timedelta(days=1)
        self.end = self.start + timedelta(hours=2)

    def notes(self, user):
        return list(Notification.objects.filter(user=user, kind='assignment').values_list('title', 'url'))

    def test_technician_is_notified_when_assigned(self):
        from maintenance.models import MaintenanceTicket
        from maintenance.team import set_team
        with self.captureOnCommitCallbacks(execute=True):
            ticket = MaintenanceTicket.objects.create(
                equipment=self.equipment, type='maintenance', status='planned', planned_start=self.start,
                planned_end=self.end, technician=self.users[0].technician_profile)
        url = reverse('technician_ticket_detail', args=[ticket.pk])
        self.assertEqual(self.notes(self.users[0]), [(f'Nouvelle intervention #{ticket.pk}', url)])
        # Simple modification : pas de nouvelle notification. Réassignation : le nouveau technicien, dans sa langue.
        with self.captureOnCommitCallbacks(execute=True):
            ticket.description = 'Autre'
            ticket.save()
            ticket.technician = self.users[1].technician_profile
            ticket.save()
        self.assertEqual(self.notes(self.users[0]), [])  # plus son intervention : le lien mènerait à une page 404
        self.assertEqual(self.notes(self.users[1]), [(f'Nieuwe interventie #{ticket.pk}', url)])
        # Équipe : chaque membre ajouté.
        with self.captureOnCommitCallbacks(execute=True):
            team = MaintenanceTicket.objects.create(equipment=self.equipment, type='maintenance', kind='team',
                                                    status='planned', planned_start=self.start, planned_end=self.end)
            set_team(team, [self.users[2].technician_profile])
        self.assertEqual(self.notes(self.users[2])[0][0], f'New intervention #{team.pk}')

    def ticket(self, **values):
        from maintenance.models import MaintenanceTicket
        with self.captureOnCommitCallbacks(execute=True):
            return MaintenanceTicket.objects.create(equipment=self.equipment, type='maintenance', planned_start=self.start,
                                                    planned_end=self.end, **values)

    def test_deleted_ticket_takes_its_notifications_away(self):
        kept = self.ticket(technician=self.users[0].technician_profile)
        self.ticket(technician=self.users[0].technician_profile).delete()
        self.assertEqual([title for title, _url in self.notes(self.users[0])], [f'Nouvelle intervention #{kept.pk}'])

    def test_canceled_ticket_keeps_the_notification(self):
        ticket = self.ticket(technician=self.users[0].technician_profile)
        ticket.status = 'canceled'
        ticket.save()
        self.assertEqual(len(self.notes(self.users[0])), 1)

    def test_member_removed_from_a_team(self):
        from maintenance.team import set_team
        ticket = self.ticket(kind='team')
        with self.captureOnCommitCallbacks(execute=True):
            set_team(ticket, [user.technician_profile for user in self.users[:2]])
        set_team(ticket, [self.users[1].technician_profile])
        self.assertEqual((len(self.notes(self.users[0])), len(self.notes(self.users[1]))), (0, 1))

    def test_arabic_technician(self):
        self.users[0].language = 'ar'
        self.users[0].save()
        ticket = self.ticket(technician=self.users[0].technician_profile)
        self.assertEqual(self.notes(self.users[0])[0][0], f'تدخل جديد #{ticket.pk}')
