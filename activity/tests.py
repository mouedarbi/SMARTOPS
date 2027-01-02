"""
Fichier : tests.py
Projet : SMARTOPS (Core Application)
Application : activity
Description : Journal d'activité : ce qui est noté (données, rôles, droits, mots de passe, connexions), par qui (web,
              API mobile, système), ce qui ne l'est jamais (secrets), et l'écran (accès, filtres, lecture seule).
"""

import datetime
from types import SimpleNamespace
from unittest import mock

from auditlog.registry import auditlog
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import Model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import rights
from accounts.models import CustomUser
from activity import tracking
from activity.models import ActivityEntry
from activity.recorder import tracked_update
from inventory.models import Building, Client, Equipment, EquipmentType
from inventory.services import archive
from licensing.models import Plugin
from notifications.models import Notification
from system.models import SystemConfiguration

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
CREATE, UPDATE, DELETE = ActivityEntry.Action.CREATE, ActivityEntry.Action.UPDATE, ActivityEntry.Action.DELETE
PASSWORD = 'Un-mot-de-passe-9'


def entries(model=None, **filters):
    found = ActivityEntry.objects.filter(**filters)
    return found.filter(content_type=ContentType.objects.get_for_model(model)) if model else found


@override_settings(**FAST)
class ActivityTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='ac_root', email='r@example.com', password=PASSWORD)
        self.admin = CustomUser.objects.create_user(username='ac_admin', password=PASSWORD, role='admin')
        self.manager = CustomUser.objects.create_user(username='ac_manager', password=PASSWORD, role='manager')
        config = SystemConfiguration.get_instance()  # sinon créée, et notée, à la première page affichée
        config.company_name = 'Ma Société'
        config.save()
        self.client.force_login(self.admin)
        ActivityEntry.objects.all().delete()


class RecordingTestCase(ActivityTestCase):

    def test_create_update_delete_with_author(self):
        self.client.post(reverse('equipment_type_list'), {})  # une requête sans changement ne laisse rien
        self.assertFalse(entries().exists())
        with rights.acting_as(self.admin):
            kind = EquipmentType.objects.create(name='Pompe')
            kind.name = 'Pompe à eau'
            kind.save()
            kind.save()  # rien de changé : rien de noté
            kind.delete()
        found = list(entries(EquipmentType).order_by('id'))
        self.assertEqual([entry.action for entry in found], [CREATE, UPDATE, DELETE])
        self.assertEqual({(entry.actor, entry.actor_label) for entry in found}, {(self.admin, 'ac_admin')})
        self.assertEqual(found[1].changes, {'name': ['Pompe', 'Pompe à eau']})
        self.assertEqual(found[2].object_repr, 'Pompe à eau')

    def test_outside_a_request_the_author_is_the_system(self):
        EquipmentType.objects.create(name='Pompe')
        entry = entries(EquipmentType).get()
        self.assertEqual((entry.actor, entry.actor_label), (None, 'système'))

    def test_archiving_notes_every_archived_item(self):
        """archive() passe par des modifications en masse, invisibles pour les signaux de Django."""
        client = Client.objects.create(name='ACME')
        building = Building.objects.create(client=client, name='Siège', address='Rue 1')
        kind = EquipmentType.objects.create(name='Pompe')
        for number in ('S1', 'S2'):
            Equipment.objects.create(building=building, name='P', equipment_type=kind, serial_number=number,
                                     installed_at=datetime.date(2026, 1, 1))
        Equipment.objects.filter(serial_number='S2').update(is_active=False)
        ActivityEntry.objects.all().delete()
        with rights.acting_as(self.admin):
            archive(client)
        self.assertEqual(sorted(entries().values_list('object_repr', flat=True)), ['ACME', 'P (S1)', 'Siège (ACME)'])
        for entry in entries():
            self.assertEqual((entry.action, entry.actor, entry.changes), (UPDATE, self.admin, {'is_active': ['True', 'False']}))

    def test_tracked_update_of_an_untracked_model(self):
        Notification.objects.create(user=self.admin, title='x')
        self.assertEqual(tracked_update(Notification.objects.all(), title='y'), 1)
        self.assertEqual(Notification.objects.get().title, 'y')
        self.assertFalse(entries().exists())

    def test_role_deletion(self):
        group = Group.objects.create(name='Chef de chantier')
        group.permissions.add(*Permission.objects.filter(codename__in=('view_client', 'view_building')))
        ActivityEntry.objects.all().delete()
        self.client.post(reverse('group_delete', args=[group.pk]))
        rights_entry, deletion = entries(Group).order_by('id')
        self.assertEqual(rights_entry.event, ActivityEntry.RIGHTS_REMOVED)
        self.assertEqual(rights_entry.additional_data['values'], ['inventory.view_building', 'inventory.view_client'])
        self.assertEqual((deletion.action, deletion.event, deletion.object_repr, deletion.actor_label),
                         (DELETE, '', 'Chef de chantier', 'ac_admin'))

    def test_user_rights_and_status(self):
        with rights.acting_as(self.root):
            self.manager.groups.add(Group.objects.get(name='Technicien'))
            self.manager.is_staff = True
            self.manager.save()
        added, status = entries(CustomUser).order_by('id')
        self.assertEqual((added.event, added.additional_data['values'], added.object_repr),
                         (ActivityEntry.RIGHTS_ADDED, ['Technicien'], 'ac_manager'))
        self.assertEqual(status.changes, {'is_staff': ['False', 'True']})

    def test_logical_deletion_of_a_user_is_a_deletion(self):
        self.client.post(reverse('user_delete', args=[self.manager.pk]))
        entry = entries(CustomUser).get()
        self.assertEqual((entry.action, entry.object_repr, entry.actor), (DELETE, 'ac_manager', self.admin))

    def test_a_user_who_erases_itself_keeps_its_name(self):
        with rights.acting_as(self.manager):
            CustomUser.objects.get(pk=self.manager.pk).delete()
        entry = entries(CustomUser, action=DELETE).get()
        self.assertEqual((entry.actor, entry.actor_label), (None, 'ac_manager'))

    def test_password_change_is_noted_without_its_content(self):
        self.manager.set_password('Un-autre-secret-7')
        self.manager.save()
        entry = entries(CustomUser).get()
        self.assertEqual((entry.event, entry.changes), (ActivityEntry.PASSWORD, None))
        CustomUser.objects.create_user(username='ac_new', password='Un-autre-secret-7')
        creation = entries(CustomUser, object_repr='ac_new').get()  # création : pas de ligne « mot de passe changé »
        self.assertNotIn('password', creation.changes)

    def test_hash_upgrade_at_login_is_not_a_password_change(self):
        with self.settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.PBKDF2PasswordHasher',
                                             'django.contrib.auth.hashers.MD5PasswordHasher']):
            before = self.manager.password
            self.assertTrue(self.manager.check_password(PASSWORD))
            self.assertNotEqual(self.manager.password, before)
        self.assertFalse(entries().exists())

    def test_secrets_are_never_written(self):
        plugin = Plugin.objects.create(slug='m', name='M', license_key='CLE-SECRETE')
        plugin.license_key = 'AUTRE-SECRET'
        plugin.save()
        config = SystemConfiguration.get_instance()
        config.installation_secret = 'SECRET-PORTAIL'
        config.save()
        update = entries(Plugin, action=UPDATE).get()
        self.assertEqual(update.changes, {'license_key': [tracking.MASK, tracking.MASK]})
        written = ' '.join(str(values) for values in entries().values_list('changes', 'object_repr', 'additional_data'))
        for secret in ('CLE-SECRETE', 'AUTRE-SECRET', 'SECRET-PORTAIL', str(config.installation_uuid)):
            self.assertNotIn(secret, written)


class ConnectionTestCase(ActivityTestCase):

    def test_web_login_logout_and_failure(self):
        self.client.logout()
        ActivityEntry.objects.all().delete()
        url = reverse('login')
        self.client.post(url, {'username': 'ac_manager', 'password': 'faux'}, HTTP_X_REAL_IP='10.1.2.3')
        self.client.post(url, {'username': 'ac_manager', 'password': PASSWORD})
        self.client.post(reverse('logout'))
        failed, login, logout = entries().order_by('id')
        self.assertEqual((failed.event, failed.object_repr, failed.actor, failed.actor_label, failed.remote_addr),
                         (ActivityEntry.LOGIN_FAILED, 'ac_manager', None, '', '10.1.2.3'))
        self.assertEqual((login.event, login.actor), (ActivityEntry.LOGIN, self.manager))
        self.assertEqual((logout.event, logout.actor), (ActivityEntry.LOGOUT, self.manager))
        self.assertNotIn('faux', str(list(entries().values())))

    def test_mobile_login_and_author_of_an_api_change(self):
        self.client.logout()
        ActivityEntry.objects.all().delete()
        response = self.client.post(reverse('api_token_obtain'), {'username': 'ac_manager', 'password': PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(entries().get().event, ActivityEntry.LOGIN)
        response = self.client.post('/api/v1/clients/', {'name': 'Via API', 'address': 'Rue 1', 'contact_name': 'X',
                                                         'email': 'x@example.com', 'phone': '02'},
                                    HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(entries(Client).get().actor, self.manager)


class ModuleTrackingTestCase(ActivityTestCase):
    """Modules : suivis sans rien écrire, sauf ce que leur AppConfig écarte. Notification sert de modèle non suivi."""

    def config(self, **attributes):
        return SimpleNamespace(name='fake', get_models=lambda: [Notification], **attributes)

    def test_models_of_a_module_are_tracked(self):
        self.addCleanup(auditlog.unregister, Notification)
        fake = self.config()
        with self.settings(DYNAMIC_PLUGIN_APPS=['fake']), \
                mock.patch.object(tracking.apps, 'get_app_configs', return_value=[fake]):
            tracking.track_modules()
        Notification.objects.create(user=self.admin, title='x')
        self.assertEqual(entries(Notification).get().action, CREATE)

    def test_a_module_can_exclude_a_model(self):
        tracking.track_app(self.config(activity_excluded_models=('Notification',)))
        self.assertFalse(auditlog.contains(Notification))

    def test_every_tracked_model_has_a_readable_name(self):
        """Sans __str__, le journal afficherait « WorkPeriod object (3) »."""
        self.assertEqual([model.__name__ for model in auditlog.get_models() if model.__str__ is Model.__str__], [])

    def test_sensitive_names(self):
        for name in ('password', 'license_key', 'api_key', 'access_token', 'client_secret', 'iban'):
            self.assertTrue(tracking.SENSITIVE_NAME.search(name), name)
        for name in ('name', 'name_key', 'keyboard', 'opinion', 'status'):
            self.assertFalse(tracking.SENSITIVE_NAME.search(name), name)


class ScreenTestCase(ActivityTestCase):

    def log(self, **params):
        return self.client.get(reverse('activity_log'), params)

    def shown(self, **params):
        response = self.log(**params)
        self.assertEqual(response.status_code, 200)
        return [row['entry'].object_repr for row in response.context['rows']]

    def test_access(self):
        self.assertEqual(self.log().status_code, 200)
        self.assertContains(self.log(), reverse('activity_log'))
        self.client.force_login(self.manager)
        self.assertEqual(self.log().status_code, 403)
        self.assertNotContains(self.client.get(reverse('dashboard')), reverse('activity_log'))
        self.client.logout()
        self.assertEqual(self.log().status_code, 302)

    def test_readable_details(self):
        client = Client.objects.create(name='<b>ACME</b>', status='lead')
        client.status = 'prospect'
        client.save()
        group = Group.objects.create(name='Chef')
        group.permissions.add(Permission.objects.get(codename='view_client'))
        response = self.log()
        rows = {(row['kind'], str(row['action'])): row for row in response.context['rows']}
        self.assertEqual(rows['Client', 'Modification']['changes'], [{'label': 'Statut', 'old': 'Lead', 'new': 'Prospect'}])
        self.assertEqual(rows['Groupe', 'Droits ajoutés']['rights'], ['Consulter : Client'])
        self.assertContains(response, '&lt;b&gt;ACME&lt;/b&gt;')
        self.assertNotContains(response, '<b>ACME</b>')

    def test_translated(self):
        Client.objects.create(name='ACME')
        for language, title, action in (('nl', 'Activiteitenlogboek', 'Aanmaak'), ('en', 'Activity log', 'Creation'),
                                        ('ar', 'سجل النشاط', 'إنشاء')):
            self.admin.language = language
            self.admin.save()
            response = self.log()
            self.assertContains(response, title, msg_prefix=language)
            self.assertContains(response, action, msg_prefix=language)

    def test_deleted_element_stays_readable(self):
        EquipmentType.objects.create(name='Pompe').delete()
        self.assertEqual(self.shown(action='delete'), ['Pompe'])

    def test_uninstalled_module_stays_readable(self):
        gone = ContentType.objects.create(app_label='module_parti', model='contrat')
        ActivityEntry.objects.create(content_type=gone, object_pk='1', object_repr='Contrat 1', action=UPDATE,
                                     changes={'montant': ['1', '2']})
        self.assertContains(self.log(), 'module_parti / contrat')

    def test_filters(self):
        EquipmentType.objects.create(name='Système A')
        with rights.acting_as(self.root):
            EquipmentType.objects.create(name='Racine B')
        old = entries(object_repr='Système A')
        old.update(timestamp=timezone.make_aware(datetime.datetime(2026, 3, 10, 23, 30)))
        self.assertEqual(self.shown(user=self.root.pk), ['Racine B'])
        self.assertEqual(self.shown(user='system'), ['Système A'])
        self.assertEqual(self.shown(q='racine'), ['Racine B'])
        self.assertEqual(self.shown(action='login'), [])
        self.assertEqual(self.shown(**{'from': '2026-03-10', 'to': '2026-03-10'}), ['Système A'])
        self.assertEqual(self.shown(to='2026-03-09'), [])
        self.assertEqual(self.shown(**{'from': '2026-03-11'}), ['Racine B'])

    def test_invalid_filters_are_ignored(self):
        EquipmentType.objects.create(name='Pompe')
        params = {'user': 'x', 'action': 'x', 'from': '2026-99-99', 'to': '9999-12-31', 'page': 'x'}
        self.assertEqual(self.shown(**params), ['Pompe'])

    def test_pages_keep_the_filters(self):
        for number in range(51):
            EquipmentType.objects.create(name=f'Type {number}')
        response = self.log(action='create')
        self.assertEqual(len(response.context['rows']), 50)
        self.assertContains(response, '?action=create&amp;page=2')
        self.assertEqual(self.shown(action='create', page=2), ['Type 0'])

    def test_read_only_in_django_admin(self):
        EquipmentType.objects.create(name='Pompe')
        entry = entries(EquipmentType).get()
        self.client.force_login(self.root)
        self.assertEqual(self.client.get(reverse('admin:activity_activityentry_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:activity_activityentry_changelist'), {'q': 'Pompe'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:activity_activityentry_change', args=[entry.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('admin:activity_activityentry_delete', args=[entry.pk]),
                                          {'post': 'yes'}).status_code, 403)
        self.client.post(reverse('admin:activity_activityentry_changelist'),
                         {'action': 'delete_selected', '_selected_action': [entry.pk], 'post': 'yes'})
        self.assertTrue(entries(pk=entry.pk).exists())
