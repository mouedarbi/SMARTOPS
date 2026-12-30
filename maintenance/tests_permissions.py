"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Description : Phase 4 du chantier « Permissions » : écrans de la maintenance sous permissions Django.
              Protocole § 6.1 pour chaque route, chaque méthode et chaque action (anonyme, sans droit, droit
              individuel, droit via un groupe, superutilisateur, compte inactif ou supprimé, groupes par défaut),
              règles propres aux écrans (assignation, données des autres modèles, onglets de la fiche technicien),
              et rendu des boutons, liens, filtres et formulaires selon les permissions (présence et absence).
              Règle Q1 : un écran exige aussi le droit de lire ce qu'il liste ou charge (formulaire d'intervention).
"""

from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.models import InterventionPhoto, MaintenanceTicket, TicketType
from maintenance.team import finish_work, set_team, start_work

LOGIN = '/auth/login/'

# Le formulaire d'intervention liste les clients, charge lieux et appareils, et montre le planning des techniciens.
FORM_VIEWS = (perms.CLIENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW, perms.TECHNICIAN_VIEW, perms.TICKET_VIEW)
TICKET_CREATE = (perms.TICKET_ADD,) + FORM_VIEWS
TICKET_UPDATE = (perms.TICKET_CHANGE,) + FORM_VIEWS
TICKET_REASSIGN = (perms.TICKET_ASSIGN,) + FORM_VIEWS
TICKET_CANCEL = (perms.TICKET_VIEW, perms.TICKET_CHANGE)
PLANNING = (perms.TICKET_VIEW, perms.TECHNICIAN_VIEW)

# Toutes les permissions des écrans : celles de l'Administrateur, plus la suppression (superutilisateur seul, D4).
EVERYTHING = tuple(sorted(perms.DEFAULT_GROUP_PERMISSIONS[perms.GROUP_ADMINISTRATOR] | {perms.TICKET_DELETE}))


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def bare_user(username, *labels):
    """Compte de gestion sans aucun groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=username, password='pass', role='manager')
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in set(labels)])
    return user


class Data:
    """Fabrique d'objets : chaque appel crée des objets neufs (les POST modifient l'état)."""

    counter = 0

    @classmethod
    def next(cls):
        cls.counter += 1
        return cls.counter

    @classmethod
    def technician(cls):
        user = CustomUser.objects.create_user(username=f'm_tech_{cls.next()}', password='pass', role='technician')
        return user.technician_profile

    @classmethod
    def equipment(cls):
        n = cls.next()
        customer = Client.objects.create(name=f'Client M{n}', address='Rue 1', contact_name='C',
                                         email=f'm{n}@example.com')
        building = Building.objects.create(client=customer, name=f'Lieu M{n}', address='Rue 1')
        return Equipment.objects.create(building=building, name=f'Appareil M{n}', serial_number=f'SN-P4-{n}',
                                        equipment_type=EquipmentType.objects.create(name=f'Type M{n}'),
                                        installed_at=date(2024, 1, 1))

    @classmethod
    def ticket(cls, technician=None, equipment=None, **extra):
        """Sans technicien : « En attente » ; avec : « Planifié »."""
        start = timezone.now() + timedelta(days=cls.next())
        return MaintenanceTicket.objects.create(equipment=equipment or cls.equipment(), technician=technician,
                                                type='repair', planned_start=start,
                                                planned_end=start + timedelta(hours=1), **extra)

    @classmethod
    def planned(cls):
        return cls.ticket(technician=cls.technician())

    @classmethod
    def team_ticket(cls, technicians=None):
        start = timezone.now() + timedelta(days=cls.next())
        ticket = MaintenanceTicket.objects.create(equipment=cls.equipment(), type='maintenance', kind='team',
                                                  planned_start=start, planned_end=start + timedelta(hours=8))
        set_team(ticket, technicians if technicians is not None else [cls.technician()])
        ticket.refresh_from_db()
        return ticket

    @classmethod
    def ticket_type(cls):
        n = cls.next()
        return TicketType.objects.create(code=f'type-p4-{n}', label_fr=f'Type P4 {n}')


D = Data


def detail(make_ticket=None):
    return lambda: reverse('ticket_detail', args=[(make_ticket or D.ticket)().pk])


# (libellé, nom de la route, méthode, fabrique d'URL, données du POST, permissions exigées, statut si autorisé)
ROUTES = [
    ('ticket_list', 'ticket_list', 'get', lambda: reverse('ticket_list'), None, (perms.TICKET_VIEW,), 200),
    ('ticket_detail', 'ticket_detail', 'get', detail(), None, (perms.TICKET_VIEW,), 200),
    ('ticket_detail add_photo', 'ticket_detail', 'post', detail(), {'action': 'add_photo'},
     (perms.TICKET_VIEW, perms.PHOTO_ADD), 302),
    ('ticket_detail delete_photo', 'ticket_detail', 'post', detail(), {'action': 'delete_photo', 'photo_id': '0'},
     (perms.TICKET_VIEW, perms.PHOTO_DELETE), 302),
    ('ticket_detail declare_end', 'ticket_detail', 'post', detail(D.team_ticket), {'action': 'declare_end'},
     (perms.TICKET_VIEW, perms.TICKET_CLOSE), 302),
    ('ticket_detail close_team', 'ticket_detail', 'post', detail(D.team_ticket), {'action': 'close_team'},
     (perms.TICKET_VIEW, perms.TICKET_CLOSE), 302),
    # Action de clôture sur un ticket individuel : le droit est exigé avant de regarder le ticket.
    ('ticket_detail declare_end (individuel)', 'ticket_detail', 'post', detail(), {'action': 'declare_end'},
     (perms.TICKET_VIEW, perms.TICKET_CLOSE), 302),
    ('ticket_detail sans action', 'ticket_detail', 'post', detail(), {}, (perms.TICKET_VIEW,), 302),
    ('ticket_create', 'ticket_create', 'get', lambda: reverse('ticket_create'), None, TICKET_CREATE, 200),
    ('ticket_create', 'ticket_create', 'post', lambda: reverse('ticket_create'), {}, TICKET_CREATE, 200),
    ('ticket_update', 'ticket_update', 'get', lambda: reverse('ticket_update', args=[D.ticket().pk]), None,
     TICKET_UPDATE, 200),
    ('ticket_update', 'ticket_update', 'post', lambda: reverse('ticket_update', args=[D.ticket().pk]), {},
     TICKET_UPDATE, 200),
    ('ticket_reassign', 'ticket_reassign', 'get', lambda: reverse('ticket_reassign', args=[D.planned().pk]), None,
     TICKET_REASSIGN, 200),
    ('ticket_reassign', 'ticket_reassign', 'post', lambda: reverse('ticket_reassign', args=[D.planned().pk]), {},
     TICKET_REASSIGN, 200),
    ('ticket_cancel', 'ticket_cancel', 'get', lambda: reverse('ticket_cancel', args=[D.ticket().pk]), None,
     TICKET_CANCEL, 200),
    ('ticket_cancel', 'ticket_cancel', 'post', lambda: reverse('ticket_cancel', args=[D.ticket().pk]), {},
     TICKET_CANCEL, 200),
    ('ticket_delete', 'ticket_delete', 'post', lambda: reverse('ticket_delete', args=[D.ticket().pk]), {},
     (perms.TICKET_DELETE, perms.TICKET_VIEW), 302),
    ('technician_list', 'technician_list', 'get', lambda: reverse('technician_list'), None,
     (perms.TECHNICIAN_VIEW,), 200),
    ('technician_detail', 'technician_detail', 'get', lambda: reverse('technician_detail', args=[D.technician().pk]),
     None, (perms.TECHNICIAN_VIEW,), 200),
    ('technician_detail', 'technician_detail', 'post', lambda: reverse('technician_detail', args=[D.technician().pk]),
     {'is_active': 'on', 'specialties_str': 'Gaz'}, (perms.TECHNICIAN_VIEW, perms.TECHNICIAN_CHANGE), 302),
    ('maintenance_calendar', 'maintenance_calendar', 'get', lambda: reverse('maintenance_calendar'), None,
     PLANNING, 200),
    ('ticket_type_list', 'ticket_type_list', 'get', lambda: reverse('ticket_type_list'), None,
     (perms.TICKET_TYPE_VIEW,), 200),
    ('ticket_type_create', 'ticket_type_create', 'get', lambda: reverse('ticket_type_create'), None,
     (perms.TICKET_TYPE_ADD, perms.TICKET_TYPE_VIEW), 200),
    ('ticket_type_create', 'ticket_type_create', 'post', lambda: reverse('ticket_type_create'), {},
     (perms.TICKET_TYPE_ADD, perms.TICKET_TYPE_VIEW), 200),
    ('ticket_type_edit', 'ticket_type_edit', 'get', lambda: reverse('ticket_type_edit', args=[D.ticket_type().pk]),
     None, (perms.TICKET_TYPE_CHANGE, perms.TICKET_TYPE_VIEW), 200),
    ('ticket_type_edit', 'ticket_type_edit', 'post', lambda: reverse('ticket_type_edit', args=[D.ticket_type().pk]),
     {}, (perms.TICKET_TYPE_CHANGE, perms.TICKET_TYPE_VIEW), 200),
    ('ticket_type_delete', 'ticket_type_delete', 'post',
     lambda: reverse('ticket_type_delete', args=[D.ticket_type().pk]), {},
     (perms.TICKET_TYPE_DELETE, perms.TICKET_TYPE_VIEW), 302),
    ('api_events', 'api_events', 'get', lambda: reverse('api_events'), None, (perms.TICKET_VIEW,), 200),
    ('api_events ?technician=', 'api_events', 'get',
     lambda: f"{reverse('api_events')}?technician={D.technician().pk}", None, PLANNING, 200),
    ('api_events ?technicians=', 'api_events', 'get',
     lambda: f"{reverse('api_events')}?technicians={D.technician().pk}", None, PLANNING, 200),
    ('api_get_buildings', 'api_get_buildings', 'get',
     lambda: f"{reverse('api_get_buildings')}?client_id={D.equipment().building.client_id}", None,
     (perms.BUILDING_VIEW,), 200),
    ('api_get_equipments', 'api_get_equipments', 'get',
     lambda: f"{reverse('api_get_equipments')}?building_id={D.equipment().building_id}", None,
     (perms.EQUIPMENT_VIEW,), 200),
]

# Permissions déclarées par le décorateur de chaque vue (lues par le méta-test) : (communes, par méthode).
DECLARED = {
    'ticket_list': ((perms.TICKET_VIEW,), {}),
    'ticket_detail': ((perms.TICKET_VIEW,), {}),
    'ticket_create': (TICKET_CREATE, {}),
    'ticket_update': (TICKET_UPDATE, {}),
    'ticket_reassign': (TICKET_REASSIGN, {}),
    'ticket_cancel': (TICKET_CANCEL, {}),
    'ticket_delete': ((perms.TICKET_DELETE, perms.TICKET_VIEW), {}),
    'technician_list': ((perms.TECHNICIAN_VIEW,), {}),
    'technician_detail': ((perms.TECHNICIAN_VIEW, perms.TECHNICIAN_CHANGE),
                          {'GET': (perms.TECHNICIAN_VIEW,), 'POST': (perms.TECHNICIAN_VIEW, perms.TECHNICIAN_CHANGE)}),
    'maintenance_calendar': (PLANNING, {}),
    'ticket_type_list': ((perms.TICKET_TYPE_VIEW,), {}),
    'ticket_type_create': ((perms.TICKET_TYPE_ADD, perms.TICKET_TYPE_VIEW), {}),
    'ticket_type_edit': ((perms.TICKET_TYPE_CHANGE, perms.TICKET_TYPE_VIEW), {}),
    'ticket_type_delete': ((perms.TICKET_TYPE_DELETE, perms.TICKET_TYPE_VIEW), {}),
    'api_events': ((perms.TICKET_VIEW,), {}),
    'api_get_buildings': ((perms.BUILDING_VIEW,), {}),
    'api_get_equipments': ((perms.EQUIPMENT_VIEW,), {}),
}


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MaintenanceViewsAccessTestCase(TestCase):
    """§ 6.1 pour chaque route, chaque méthode et chaque action des écrans de la maintenance."""

    def call(self, method, url, data, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        if method == 'get':
            return self.client.get(url)
        return self.client.post(url, data or {})

    def assertSentToLogin(self, response, url):
        self.assertEqual(response.status_code, 302)
        parts = urlsplit(response.url)
        self.assertEqual(parts.path, LOGIN)
        self.assertEqual(parse_qs(parts.query)['next'], [url])

    def assertAllowed(self, label, method, url, data, expected, user):
        response = self.call(method, url, data, user)
        self.assertEqual(response.status_code, expected, f'{label} {method.upper()} {url}')
        if expected == 302:
            self.assertFalse(response.url.startswith(LOGIN), response.url)

    def routes(self):
        for label, name, method, make_url, data, required, expected in ROUTES:
            yield f'{label} {method.upper()}', name, method, make_url, data, required, expected

    def test_anonymous_is_sent_to_login(self):
        for label, _name, method, make_url, data, _required, _expected in self.routes():
            with self.subTest(route=label):
                url = make_url()
                self.assertSentToLogin(self.call(method, url, data), url)

    def test_without_one_required_permission_gets_403(self):
        """Toutes les permissions sauf UNE de celles exigées : 403, pour chacune."""
        for label, _name, method, make_url, data, required, _expected in self.routes():
            for missing in required:
                with self.subTest(route=label, missing=missing):
                    user = bare_user(f'm_none_{D.next()}', *[p for p in EVERYTHING if p != missing])
                    self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_individual_permissions(self):
        for label, _name, method, make_url, data, required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url(), data, expected, bare_user(f'm_ind_{D.next()}', *required))

    def test_permissions_through_a_group(self):
        for label, _name, method, make_url, data, required, expected in self.routes():
            with self.subTest(route=label):
                group = Group.objects.create(name=f'Groupe M{D.next()}')
                group.permissions.add(*[permission(p) for p in set(required)])
                user = bare_user(f'm_grp_{D.next()}')
                user.groups.add(group)
                self.assertAllowed(label, method, make_url(), data, expected, user)

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='m_root', email='root@example.com', password='pass')
        for label, _name, method, make_url, data, _required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url(), data, expected, root)

    def test_inactive_or_deleted_user_with_permissions_is_refused(self):
        for label, _name, method, make_url, data, required, _expected in self.routes():
            with self.subTest(route=label, account='inactif'):
                user = bare_user(f'm_off_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                response = self.call(method, make_url(), data, user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(route=label, account='supprimé'):
                user = bare_user(f'm_del_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        """Administrateur et Gestionnaire : tout, sauf la suppression (superutilisateur seul, D4). Technicien : rien."""
        admin = CustomUser.objects.create_user(username='m_admin', password='pass', role='admin')
        manager = CustomUser.objects.create_user(username='m_manager', password='pass', role='manager')
        tech = CustomUser.objects.create_user(username='m_tech', password='pass', role='technician')
        for label, name, method, make_url, data, _required, expected in self.routes():
            for user in (admin, manager):
                with self.subTest(route=label, role=user.role):
                    if name == 'ticket_delete':
                        self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)
                    else:
                        self.assertAllowed(label, method, make_url(), data, expected, user)
            with self.subTest(route=label, role='technician'):
                self.assertEqual(self.call(method, make_url(), data, tech).status_code, 403)

    def test_state_changing_views_still_require_post(self):
        user = CustomUser.objects.create_superuser(username='m_get', email='g@example.com', password='pass')
        for label, name, _method, make_url, _data, _required, _expected in self.routes():
            if name in ('ticket_delete', 'ticket_type_delete'):
                with self.subTest(route=label):
                    self.assertEqual(self.call('get', make_url(), None, user).status_code, 405)

    def test_required_permissions_are_declared(self):
        urls = {name: make_url for _label, name, _method, make_url, _data, _required, _expected in ROUTES}
        self.assertEqual(set(urls), set(DECLARED))
        for name, (every, by_method) in DECLARED.items():
            with self.subTest(view=name):
                view = resolve(urlsplit(urls[name]()).path).func
                self.assertEqual(view.required_permissions, tuple(sorted(set(every))))
                self.assertEqual({method: tuple(sorted(values)) for method, values
                                  in view.required_permissions_by_method.items()},
                                 {method: tuple(sorted(values)) for method, values in by_method.items()})

    def test_ticket_actions_declare_their_permissions(self):
        """Actions POST de la fiche d'intervention : chacune sa permission, en plus de la lecture du ticket."""
        from maintenance.views import TICKET_ACTION_PERMISSIONS
        self.assertEqual(TICKET_ACTION_PERMISSIONS, {
            'add_photo': (perms.PHOTO_ADD,),
            'delete_photo': (perms.PHOTO_DELETE,),
            'declare_end': (perms.TICKET_CLOSE,),
            'close_team': (perms.TICKET_CLOSE,),
        })


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MaintenanceScreensRulesTestCase(TestCase):
    """Règles propres aux écrans : assignation, données d'autres modèles, onglets de la fiche technicien."""

    def login(self, *labels):
        user = bare_user(f'm_rule_{D.next()}', *labels)
        self.client.force_login(user)
        return user

    def creation_data(self, equipment, technician):
        return {
            'client': equipment.building.client_id, 'building': equipment.building_id, 'equipment': equipment.pk,
            'kind': 'individual', 'technician': technician.pk, 'type': 'repair',
            'planned_date': (timezone.localdate() + timedelta(days=30)).isoformat(),
            'start_time_slot': '09:00', 'duration_seconds': 3600, 'description': 'Contrôle.',
        }

    def test_creation_assigns_a_technician_only_with_assign_ticket(self):
        technician = D.technician()
        for labels, assigned in ((TICKET_CREATE, False), (TICKET_CREATE + (perms.TICKET_ASSIGN,), True)):
            with self.subTest(assign=assigned):
                self.login(*labels)
                equipment = D.equipment()
                form = self.client.get(reverse('ticket_create')).context['form']
                self.assertEqual(form.fields['technician'].disabled, not assigned)
                self.assertEqual(form.fields['team'].disabled, not assigned)
                self.assertEqual(form.fields['kind'].disabled, not assigned)
                response = self.client.post(reverse('ticket_create'), self.creation_data(equipment, technician))
                self.assertEqual(response.status_code, 302)
                ticket = MaintenanceTicket.objects.get(equipment=equipment)
                self.assertEqual(ticket.technician, technician if assigned else None)
                self.assertEqual(ticket.status, 'planned' if assigned else 'pending')

    def test_planning_update_changes_the_technician_only_with_assign_ticket(self):
        technician = D.technician()
        for labels, assigned in ((TICKET_UPDATE, False), (TICKET_UPDATE + (perms.TICKET_ASSIGN,), True)):
            with self.subTest(assign=assigned):
                self.login(*labels)
                ticket = D.ticket()
                response = self.client.get(reverse('ticket_update', args=[ticket.pk]))
                self.assertEqual(response.context['technician_editable'], assigned)
                response = self.client.post(reverse('ticket_update', args=[ticket.pk]),
                                            self.creation_data(ticket.equipment, technician))
                self.assertEqual(response.status_code, 302)
                ticket.refresh_from_db()
                self.assertEqual(ticket.technician, technician if assigned else None)

    def test_equipment_summary_shows_its_last_intervention_only_with_view_maintenanceticket(self):
        equipment = D.equipment()
        now = timezone.now()
        done = D.ticket(equipment=equipment, status='done', effective_start=now - timedelta(days=2),
                        effective_end=now - timedelta(days=2) + timedelta(hours=1))
        done.planned_start, done.planned_end = now - timedelta(days=2), now - timedelta(days=2) + timedelta(hours=1)
        done.save()
        MaintenanceTicket.objects.filter(pk=done.pk).update(status='done')
        url = f"{reverse('api_get_equipments')}?id={equipment.pk}"
        for labels, shown in (((perms.EQUIPMENT_VIEW,), False), ((perms.EQUIPMENT_VIEW, perms.TICKET_VIEW), True)):
            with self.subTest(shown=shown):
                self.login(*labels)
                last = self.client.get(url).json()['last_ticket']
                if shown:
                    self.assertEqual(last['url'], reverse('ticket_detail', args=[done.pk]))
                else:
                    self.assertIsNone(last)

    def test_technician_sheet_without_view_maintenanceticket_shows_only_the_profile(self):
        technician = D.technician()
        ticket = D.ticket(technician=technician)
        url = reverse('technician_detail', args=[technician.pk])
        self.login(perms.TECHNICIAN_VIEW)
        for tab in ('', 'planning', 'interventions', 'statistiques', 'profil'):
            with self.subTest(tab=tab):
                response = self.client.get(f'{url}?tab={tab}')
                self.assertEqual(response.context['tab'], 'profil')
                html = response.content.decode()
                self.assertNotIn(reverse('ticket_detail', args=[ticket.pk]), html)
                self.assertNotIn(reverse('api_events'), html)
                self.assertNotIn('stats', response.context)
                self.assertNotIn('interventions', response.context)
        self.login(perms.TECHNICIAN_VIEW, perms.TICKET_VIEW)
        self.assertEqual(self.client.get(url).context['tab'], 'planning')
        self.assertContains(self.client.get(f'{url}?tab=interventions'),
                            reverse('ticket_detail', args=[ticket.pk]))

    def test_technician_profile_is_read_only_without_change_technician(self):
        technician = D.technician()
        technician.specialties = ['Gaz']
        technician.save()
        url = f"{reverse('technician_detail', args=[technician.pk])}?tab=profil"
        self.login(perms.TECHNICIAN_VIEW)
        html = self.client.get(url).content.decode()
        self.assertIn('Gaz', html)
        self.assertNotIn('name="specialties_str"', html)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MaintenanceScreensElementsTestCase(TestCase):
    """
    Boutons, liens, filtres et formulaires des écrans de la maintenance : affichés si et seulement si l'utilisateur
    a les permissions de la page visée ou de l'action (§ 6.1, éléments d'interface : présence ET absence).
    """

    def setUp(self):
        import shutil
        import tempfile
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

        self.pending = D.ticket()
        self.planned = D.planned()
        now = timezone.now()
        self.done = D.ticket(technician=D.technician())
        MaintenanceTicket.objects.filter(pk=self.done.pk).update(
            status='done', effective_start=now - timedelta(hours=2), effective_end=now - timedelta(hours=1))
        self.photo = InterventionPhoto.objects.create(
            ticket=self.pending, uploaded_by=self.planned.technician.user,
            image=SimpleUploadedFile('vanne.jpg', b'photo-bytes', content_type='image/jpeg'))
        # Équipe au travail : déclaration d'un oubli d'arrêt. Équipe arrêtée : clôture.
        self.working_member = D.technician()
        self.working = D.team_ticket([self.working_member])
        start_work(self.working, self.working_member, now=self.working.planned_start)
        stopped_member = D.technician()
        self.stopped = D.team_ticket([stopped_member])
        start_work(self.stopped, stopped_member, now=self.stopped.planned_start)
        finish_work(self.stopped, stopped_member, now=self.stopped.planned_start + timedelta(hours=1))
        self.technician = self.planned.technician
        self.ticket_type = D.ticket_type()

    def elements(self):
        """(page, permissions de la page, élément, marqueur dans le HTML, permissions qui font apparaître l'élément)"""
        pending, planned, done = self.pending, self.planned, self.done
        pending_page = reverse('ticket_detail', args=[pending.pk])
        planned_page = reverse('ticket_detail', args=[planned.pk])
        done_page = reverse('ticket_detail', args=[done.pk])
        technician_page = reverse('technician_detail', args=[self.technician.pk])
        create_link = f'href="{reverse("ticket_create")}"'
        create_needs = (perms.TICKET_ADD, perms.CLIENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW,
                        perms.TECHNICIAN_VIEW)
        form_needs = (perms.CLIENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW, perms.TECHNICIAN_VIEW)
        building = done.building
        return [
            (reverse('ticket_list'), (perms.TICKET_VIEW,), 'nouveau ticket (liste)', create_link, create_needs),
            (reverse('ticket_list'), (perms.TICKET_VIEW,), 'filtre technicien', '<select name="technician"',
             (perms.TECHNICIAN_VIEW,)),
            (reverse('ticket_list'), (perms.TICKET_VIEW,), 'filtre lieu', '<select name="building"',
             (perms.BUILDING_VIEW,)),
            (reverse('ticket_list'), (perms.TICKET_VIEW,), 'filtre client', '<select name="client"',
             (perms.CLIENT_VIEW,)),
            (pending_page, (perms.TICKET_VIEW,), 'modifier la planification',
             f'href="{reverse("ticket_update", args=[pending.pk])}"', (perms.TICKET_CHANGE,) + form_needs),
            (planned_page, (perms.TICKET_VIEW,), 'modifier la description',
             f'href="{reverse("ticket_update", args=[planned.pk])}"', (perms.TICKET_CHANGE,) + form_needs),
            (planned_page, (perms.TICKET_VIEW,), 'réassigner',
             f'href="{reverse("ticket_reassign", args=[planned.pk])}"', (perms.TICKET_ASSIGN,) + form_needs),
            (pending_page, (perms.TICKET_VIEW,), 'annuler le ticket',
             f'href="{reverse("ticket_cancel", args=[pending.pk])}"', (perms.TICKET_CHANGE,)),
            # Menu ouvert par le seul droit de supprimer : l'annulation n'y figure pas sans change_maintenanceticket.
            (pending_page, (perms.TICKET_VIEW, perms.TICKET_DELETE), 'annuler le ticket (menu de suppression)',
             f'href="{reverse("ticket_cancel", args=[pending.pk])}"', (perms.TICKET_CHANGE,)),
            (pending_page, (perms.TICKET_VIEW,), 'menu « Plus »', 'class="relative js-menu"',
             (perms.TICKET_CHANGE,)),
            (pending_page, (perms.TICKET_VIEW,), 'supprimer le ticket',
             f'action="{reverse("ticket_delete", args=[pending.pk])}"', (perms.TICKET_DELETE,)),
            (done_page, (perms.TICKET_VIEW,), 'client du ticket',
             f'href="{reverse("client_detail", args=[building.client_id])}"', (perms.CLIENT_VIEW,)),
            (done_page, (perms.TICKET_VIEW,), 'lieu du ticket',
             f'href="{reverse("building_detail", args=[building.pk])}"', (perms.BUILDING_VIEW,)),
            (done_page, (perms.TICKET_VIEW,), 'appareil du ticket',
             f'href="{reverse("equipment_detail", args=[done.equipment_id])}"', (perms.EQUIPMENT_VIEW,)),
            # En-tête et rapport de clôture : les deux liens vers le technicien.
            (done_page, (perms.TICKET_VIEW,), 'technicien du ticket',
             f'href="{reverse("technician_detail", args=[done.technician_id])}"', (perms.TECHNICIAN_VIEW,)),
            # En-tête et sessions de l'équipe : les liens vers chaque membre.
            (reverse('ticket_detail', args=[self.working.pk]), (perms.TICKET_VIEW,), 'membre de l\'équipe',
             f'href="{reverse("technician_detail", args=[self.working_member.pk])}"', (perms.TECHNICIAN_VIEW,)),
            (pending_page, (perms.TICKET_VIEW,), 'ajouter une photo', 'value="add_photo"', (perms.PHOTO_ADD,)),
            (pending_page, (perms.TICKET_VIEW,), 'bouton d\'ajout de photo', '<button type="button" class="js-photo-add', (perms.PHOTO_ADD,)),
            (pending_page, (perms.TICKET_VIEW,), 'supprimer une photo', 'value="delete_photo"',
             (perms.PHOTO_DELETE,)),
            (reverse('ticket_detail', args=[self.working.pk]), (perms.TICKET_VIEW,), 'déclarer un oubli d\'arrêt',
             'value="declare_end"', (perms.TICKET_CLOSE,)),
            (reverse('ticket_detail', args=[self.stopped.pk]), (perms.TICKET_VIEW,), 'clôturer l\'équipe',
             'value="close_team"', (perms.TICKET_CLOSE,)),
            (technician_page, (perms.TECHNICIAN_VIEW,), 'onglet planning', 'href="?tab=planning"',
             (perms.TICKET_VIEW,)),
            (technician_page, (perms.TECHNICIAN_VIEW,), 'onglet interventions', 'href="?tab=interventions"',
             (perms.TICKET_VIEW,)),
            (technician_page, (perms.TECHNICIAN_VIEW,), 'onglet statistiques', 'href="?tab=statistiques"',
             (perms.TICKET_VIEW,)),
            (technician_page, (perms.TECHNICIAN_VIEW,), 'ouvrir dans le planning',
             f'href="{reverse("maintenance_calendar")}?technician={self.technician.pk}"', (perms.TICKET_VIEW,)),
            (f'{technician_page}?tab=profil', (perms.TECHNICIAN_VIEW,), 'formulaire du profil',
             'action="?tab=profil"', (perms.TECHNICIAN_CHANGE,)),
            (reverse('maintenance_calendar'), PLANNING, 'nouveau ticket (planning)', create_link,
             (perms.TICKET_ADD, perms.CLIENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW)),
            (reverse('ticket_type_list'), (perms.TICKET_TYPE_VIEW,), 'ajouter un type',
             f'href="{reverse("ticket_type_create")}"', (perms.TICKET_TYPE_ADD,)),
            (reverse('ticket_type_list'), (perms.TICKET_TYPE_VIEW,), 'modifier un type',
             f'href="{reverse("ticket_type_edit", args=[self.ticket_type.pk])}"', (perms.TICKET_TYPE_CHANGE,)),
            (reverse('ticket_type_list'), (perms.TICKET_TYPE_VIEW,), 'supprimer un type',
             f'action="{reverse("ticket_type_delete", args=[self.ticket_type.pk])}"', (perms.TICKET_TYPE_DELETE,)),
        ]

    def render(self, url, *labels):
        user = bare_user(f'm_el_{D.next()}', *labels)
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()

    def test_element_is_shown_with_its_permissions(self):
        for page, page_perms, label, marker, needed in self.elements():
            with self.subTest(element=label):
                self.assertIn(marker, self.render(page, *page_perms, *needed))

    def test_element_is_hidden_without_one_of_its_permissions(self):
        for page, page_perms, label, marker, needed in self.elements():
            for missing in needed:
                with self.subTest(element=label, missing=missing):
                    granted = [p for p in needed if p != missing]
                    self.assertNotIn(marker, self.render(page, *page_perms, *granted))

    def test_default_groups_see_the_elements_as_today(self):
        """Administrateur et Gestionnaire : tout comme aujourd'hui, sauf « Supprimer » (superutilisateur seul, D4)."""
        for role in ('admin', 'manager'):
            user = CustomUser.objects.create_user(username=f'm_el_{role}', password='pass', role=role)
            self.client.force_login(user)
            for page, _page_perms, label, marker, _needed in self.elements():
                with self.subTest(role=role, element=label):
                    response = self.client.get(page)
                    self.assertEqual(response.status_code, 200)
                    if label == 'supprimer le ticket':
                        self.assertNotIn(marker, response.content.decode())
                    else:
                        self.assertIn(marker, response.content.decode())
        root = CustomUser.objects.create_superuser(username='m_el_root', email='r@example.com', password='pass')
        self.client.force_login(root)
        self.assertIn(f'action="{reverse("ticket_delete", args=[self.pending.pk])}"',
                      self.client.get(reverse('ticket_detail', args=[self.pending.pk])).content.decode())


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProtectedMediaPermissionsTestCase(TestCase):
    """
    /media/ (décision D10) : photo d'intervention = droit de voir les interventions, ou intervenant terrain du ticket ;
    autre fichier = droit de voir le tableau de bord. Tout refus reste un 404 (on ne révèle rien).
    """

    def setUp(self):
        import os
        import shutil
        import tempfile
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media, DEBUG=False)
        override.enable()
        self.addCleanup(override.disable)
        os.makedirs(os.path.join(media, 'logos'))
        with open(os.path.join(media, 'logos', 'logo.png'), 'wb') as handle:
            handle.write(b'logo')
        self.other_file = '/media/logos/logo.png'
        self.worker = D.technician()
        ticket = D.ticket(technician=self.worker)
        photo = InterventionPhoto.objects.create(
            ticket=ticket, uploaded_by=self.worker.user,
            image=SimpleUploadedFile('joint.jpg', b'photo-bytes', content_type='image/jpeg'))
        self.photo = photo.image.url

    def status(self, url, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(url).status_code

    def test_photo_needs_view_maintenanceticket(self):
        self.assertEqual(self.status(self.photo, bare_user('md_t', perms.TICKET_VIEW)), 200)
        self.assertEqual(self.status(self.photo, bare_user('md_d', perms.DASHBOARD_VIEW)), 404)
        self.assertEqual(self.status(self.photo, bare_user('md_all', *[p for p in EVERYTHING
                                                                        if p != perms.TICKET_VIEW])), 404)

    def test_other_file_needs_view_dashboard(self):
        self.assertEqual(self.status(self.other_file, bare_user('mo_d', perms.DASHBOARD_VIEW)), 200)
        self.assertEqual(self.status(self.other_file, bare_user('mo_all', *[p for p in EVERYTHING
                                                                             if p != perms.DASHBOARD_VIEW])), 404)

    def test_through_a_group_and_superuser(self):
        group = Group.objects.create(name='Lecteurs médias')
        group.permissions.add(permission(perms.TICKET_VIEW), permission(perms.DASHBOARD_VIEW))
        member = bare_user('m_grp_media')
        member.groups.add(group)
        root = CustomUser.objects.create_superuser(username='m_root_media', email='m@example.com', password='pass')
        for user in (member, root):
            for url in (self.photo, self.other_file):
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.status(url, user), 200)

    def test_anonymous_inactive_or_deleted_get_404(self):
        self.assertEqual(self.status(self.photo), 404)
        inactive = bare_user('m_off_media', perms.TICKET_VIEW, perms.DASHBOARD_VIEW)
        deleted = bare_user('m_del_media', perms.TICKET_VIEW, perms.DASHBOARD_VIEW)
        CustomUser.objects.filter(pk=inactive.pk).update(is_active=False)
        CustomUser.objects.filter(pk=deleted.pk).update(is_deleted=True, deleted_at=timezone.now())
        # Intervenant terrain supprimé logiquement : plus aucune photo, même de ses tickets.
        CustomUser.objects.filter(pk=self.worker.user_id).update(is_deleted=True, deleted_at=timezone.now())
        self.assertEqual(self.status(self.photo, CustomUser.objects.get(pk=self.worker.user_id)), 404)
        for user in (inactive, deleted):
            for url in (self.photo, self.other_file):
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.status(url, user), 404)

    def test_field_worker_sees_the_photos_of_his_tickets_only(self):
        """Contrôle objet : un intervenant terrain, même d'un autre rôle, voit les photos de ses tickets."""
        self.assertEqual(self.status(self.photo, self.worker.user), 200)
        self.assertEqual(self.status(self.other_file, self.worker.user), 404)
        self.assertEqual(self.status(self.photo, D.technician().user), 404)
        manager_worker = CustomUser.objects.create_user(username='m_mgr_fw', password='pass', role='manager',
                                                        is_field_worker=True)
        manager_worker.groups.clear()
        self.assertEqual(self.status(self.photo, manager_worker), 404)
        own = D.ticket(technician=manager_worker.technician_profile)
        own_photo = InterventionPhoto.objects.create(
            ticket=own, uploaded_by=manager_worker,
            image=SimpleUploadedFile('own.jpg', b'photo-bytes', content_type='image/jpeg'))
        self.assertEqual(self.status(own_photo.image.url, manager_worker), 200)
        CustomUser.objects.filter(pk=manager_worker.pk).update(is_field_worker=False)
        self.assertEqual(self.status(own_photo.image.url, manager_worker), 404)

    def test_default_groups_keep_current_behaviour(self):
        for role in ('admin', 'manager'):
            user = CustomUser.objects.create_user(username=f'm_media_{role}', password='pass', role=role)
            for url in (self.photo, self.other_file):
                with self.subTest(role=role, url=url):
                    self.assertEqual(self.status(url, user), 200)
        self.assertEqual(self.status(self.photo, self.worker.user), 200)
        self.assertEqual(self.status(self.other_file, self.worker.user), 404)
