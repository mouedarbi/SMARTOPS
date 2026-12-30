"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : notifications
Description : Phase 9 du chantier « Permissions » : fil des notifications et lecture en connexion seule
              (login_only), chacun ne voyant et ne marquant que les siennes ; compte supprimé refusé.
"""

from urllib.parse import parse_qs, urlsplit

from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts.models import CustomUser
from notifications.models import Notification

LOGIN = '/auth/login/'


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class NotificationsAccessTestCase(TestCase):

    def setUp(self):
        self.me = CustomUser.objects.create_user(username='n_me', password='pass', role='manager')
        self.me.groups.clear()
        self.other = CustomUser.objects.create_user(username='n_other', password='pass', role='technician')
        self.mine = Notification.objects.create(user=self.me, title='Pour moi')
        self.theirs = Notification.objects.create(user=self.other, title='Pour un autre')

    def test_views_are_login_only(self):
        for name in ('notifications_feed', 'notifications_read'):
            with self.subTest(view=name):
                self.assertEqual(resolve(reverse(name)).func.required_permissions, ())

    def test_anonymous_is_sent_to_login(self):
        for method, name in (('get', 'notifications_feed'), ('post', 'notifications_read')):
            with self.subTest(view=name):
                response = getattr(self.client, method)(reverse(name))
                self.assertEqual(response.status_code, 302)
                parts = urlsplit(response.url)
                self.assertEqual(parts.path, LOGIN)
                self.assertEqual(parse_qs(parts.query)['next'], [reverse(name)])

    def test_any_account_without_permission_sees_only_its_own(self):
        self.client.force_login(self.me)
        data = self.client.get(reverse('notifications_feed')).json()
        self.assertEqual([item['id'] for item in data['latest']], [self.mine.pk])
        self.assertEqual(data['unread'], 1)

    def test_marking_read_touches_only_its_own(self):
        self.client.force_login(self.me)
        self.client.post(reverse('notifications_read'), {'id': self.theirs.pk})
        self.theirs.refresh_from_db()
        self.assertIsNone(self.theirs.read_at)
        self.client.post(reverse('notifications_read'))
        self.mine.refresh_from_db()
        self.theirs.refresh_from_db()
        self.assertIsNotNone(self.mine.read_at)
        self.assertIsNone(self.theirs.read_at)

    def test_deleted_account_is_refused(self):
        CustomUser.objects.filter(pk=self.me.pk).update(is_deleted=True, deleted_at=timezone.now())
        self.client.force_login(CustomUser.objects.get(pk=self.me.pk))
        self.assertEqual(self.client.get(reverse('notifications_feed')).status_code, 403)
        self.assertEqual(self.client.post(reverse('notifications_read')).status_code, 403)
        self.mine.refresh_from_db()
        self.assertIsNone(self.mine.read_at)

    def test_read_requires_post(self):
        self.client.force_login(self.me)
        self.assertEqual(self.client.get(reverse('notifications_read')).status_code, 405)
