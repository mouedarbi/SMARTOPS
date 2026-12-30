"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : api
Description : Phase 8 du chantier « Permissions » : API REST sous permissions Django. Protocole § 6.1 pour chaque
              action de chaque ressource (anonyme 401, sans droit 403, droit individuel, droit via un groupe,
              superutilisateur, compte inactif ou supprimé, groupes par défaut), visibilité des tickets (D3),
              actions terrain (intervenant du ticket ou droit), assignation, interventions du technicien (D5),
              points d'entrée ouverts à tout connecté, déclaration des permissions par action.
"""

import io
from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import resolve
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import permissions as perms
from accounts.models import CustomUser
from inventory.models import Building, Client, EquipmentType
from maintenance.models import MaintenanceTicket
from maintenance.tests_permissions import Data as D

EVERYTHING = tuple(sorted(set().union(*perms.DEFAULT_GROUP_PERMISSIONS.values()) | {perms.TICKET_DELETE}))
API = '/api/v1/'


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


counter = iter(range(1, 10 ** 6))


def account(prefix, *labels, field_worker=False):
    """Compte sans aucun groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=f'{prefix}_{next(counter)}', password='pass', role='manager',
                                          is_field_worker=field_worker)
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in set(labels)])
    return CustomUser.objects.get(pk=user.pk)


def png():
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', (2, 2)).save(buffer, format='PNG')
    return SimpleUploadedFile('p.png', buffer.getvalue(), content_type='image/png')


def new_client():
    n = next(counter)
    return Client.objects.create(name=f'Client API {n}', address='Rue 1', contact_name='C', email=f'a{n}@example.com')


def crud(prefix, view, add, change, delete, create, update, make, archive=True):
    """Routes d'une ressource : (libellé, méthode, URL, données, permissions exigées, statut si autorisé)."""
    detail = lambda: f'{API}{prefix}/{make().pk}/'
    routes = [
        (f'{prefix} list', 'get', lambda: f'{API}{prefix}/', None, (view,), 200),
        (f'{prefix} retrieve', 'get', detail, None, (view,), 200),
        (f'{prefix} create', 'post', lambda: f'{API}{prefix}/', create, (add, view), 201),
        (f'{prefix} partial_update', 'patch', detail, update, (change, view), 200),
        (f'{prefix} destroy', 'delete', detail, None, (delete, view), 204),
    ]
    if archive:
        routes += [
            (f'{prefix} archive', 'post', lambda: f'{API}{prefix}/{make().pk}/archive/', None, (change, view), 200),
            (f'{prefix} restore', 'post', lambda: f'{API}{prefix}/{make().pk}/restore/', None, (change, view), 200),
        ]
    return routes


def equipment_payload():
    equipment = D.equipment()
    return {'building': equipment.building_id, 'name': 'Pompe', 'equipment_type': equipment.equipment_type_id,
            'serial_number': f'SN-API-{next(counter)}', 'installed_at': '2024-02-01'}


def ticket_payload():
    start = timezone.now() + timedelta(days=next(counter))
    return {'equipment': D.equipment().pk, 'type': 'repair', 'planned_start': start.isoformat(),
            'planned_end': (start + timedelta(hours=1)).isoformat()}


ROUTES = (
    crud('clients', perms.CLIENT_VIEW, perms.CLIENT_ADD, perms.CLIENT_CHANGE, perms.CLIENT_DELETE,
         lambda: {'name': 'Nouveau', 'address': 'Rue 2', 'contact_name': 'A', 'email': 'n@example.com'},
         lambda: {'phone': '0102'}, new_client)
    + crud('buildings', perms.BUILDING_VIEW, perms.BUILDING_ADD, perms.BUILDING_CHANGE, perms.BUILDING_DELETE,
           lambda: {'client': new_client().pk, 'name': 'Lieu', 'address': 'Rue 3'},
           lambda: {'name': 'Renommé'}, lambda: Building.objects.create(client=new_client(), name='Lieu vide',
                                                                         address='Rue 4'))
    + crud('equipment-types', perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD, perms.EQUIPMENT_TYPE_CHANGE,
           perms.EQUIPMENT_TYPE_DELETE, lambda: {'name': f'Type {next(counter)}'}, lambda: {'name': f'T {next(counter)}'},
           lambda: EquipmentType.objects.create(name=f'Type libre {next(counter)}'), archive=False)
    + crud('equipments', perms.EQUIPMENT_VIEW, perms.EQUIPMENT_ADD, perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_DELETE,
           equipment_payload, lambda: {'name': 'Renommé'}, D.equipment)
    + [
        ('technicians list', 'get', lambda: f'{API}technicians/', None, (perms.TECHNICIAN_VIEW,), 200),
        ('technicians retrieve', 'get', lambda: f'{API}technicians/{D.technician().pk}/', None,
         (perms.TECHNICIAN_VIEW,), 200),
        ('tickets create', 'post', lambda: f'{API}tickets/', ticket_payload, (perms.TICKET_ADD, perms.TICKET_VIEW), 201),
        ('tickets partial_update', 'patch', lambda: f'{API}tickets/{D.ticket().pk}/', lambda: {'description': 'x'},
         (perms.TICKET_CHANGE, perms.TICKET_VIEW), 200),
        ('tickets destroy', 'delete', lambda: f'{API}tickets/{D.ticket().pk}/', None,
         (perms.TICKET_DELETE, perms.TICKET_VIEW), 204),
    ]
)


class ApiMixin:
    def call(self, method, url, data=None, user=None):
        api = APIClient()
        if user is not None:
            api.force_authenticate(user)
        payload = data() if callable(data) else data
        if method == 'get':
            return api.get(url)
        return getattr(api, method)(url, payload or {}, format='multipart' if method == 'post' and payload and
                                    any(hasattr(v, 'read') for v in payload.values()) else 'json')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApiResourcesAccessTestCase(ApiMixin, TestCase):
    """§ 6.1 pour chaque action de chaque ressource de gestion."""

    def assertAllowed(self, label, method, make_url, data, expected, user):
        response = self.call(method, make_url(), data, user)
        self.assertEqual(response.status_code, expected, f'{label} : {getattr(response, "data", "")}')

    def test_anonymous_gets_401(self):
        for label, method, make_url, data, _required, _expected in ROUTES:
            with self.subTest(route=label):
                self.assertEqual(self.call(method, make_url(), data).status_code, 401)

    def test_without_one_required_permission_gets_403(self):
        for label, method, make_url, data, required, _expected in ROUTES:
            for missing in required:
                with self.subTest(route=label, missing=missing):
                    user = account('a_none', *[p for p in EVERYTHING if p != missing])
                    self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_individual_permissions(self):
        for label, method, make_url, data, required, expected in ROUTES:
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url, data, expected, account('a_ind', *required))

    def test_permissions_through_a_group(self):
        for label, method, make_url, data, required, expected in ROUTES:
            with self.subTest(route=label):
                group = Group.objects.create(name=f'Groupe A{next(counter)}')
                group.permissions.add(*[permission(p) for p in set(required)])
                user = account('a_grp')
                user.groups.add(group)
                self.assertAllowed(label, method, make_url, data, expected, CustomUser.objects.get(pk=user.pk))

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='a_root', email='root@example.com', password='pass')
        for label, method, make_url, data, _required, expected in ROUTES:
            with self.subTest(route=label):
                self.assertAllowed(label, method, make_url, data, expected, root)

    def test_inactive_or_deleted_user_is_refused(self):
        for label, method, make_url, data, required, _expected in ROUTES:
            for state, values in (('inactif', {'is_active': False}),
                                  ('supprimé', {'is_deleted': True, 'deleted_at': timezone.now()})):
                with self.subTest(route=label, account=state):
                    user = account('a_off', *required)
                    CustomUser.objects.filter(pk=user.pk).update(**values)
                    user = CustomUser.objects.get(pk=user.pk)
                    self.assertEqual(self.call(method, make_url(), data, user).status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        """Administrateur et Gestionnaire : tout, sauf supprimer un ticket (D4 : superutilisateur seul).
        Technicien : rien."""
        users = {role: CustomUser.objects.create_user(username=f'a_{role}', password='pass', role=role)
                 for role in ('admin', 'manager', 'technician')}
        for label, method, make_url, data, _required, expected in ROUTES:
            for role in ('admin', 'manager'):
                with self.subTest(route=label, role=role):
                    if label == 'tickets destroy':
                        self.assertEqual(self.call(method, make_url(), data, users[role]).status_code, 403)
                    else:
                        self.assertAllowed(label, method, make_url, data, expected, users[role])
            with self.subTest(route=label, role='technician'):
                self.assertEqual(self.call(method, make_url(), data, users['technician']).status_code, 403)

    def test_refused_write_changes_nothing(self):
        ticket = D.ticket()
        user = account('a_ro', *[p for p in EVERYTHING if p != perms.TICKET_DELETE])
        self.call('delete', f'{API}tickets/{ticket.pk}/', None, user)
        self.assertTrue(MaintenanceTicket.objects.filter(pk=ticket.pk).exists())
        customer = new_client()
        user = account('a_ro2', *[p for p in EVERYTHING if p != perms.CLIENT_CHANGE])
        self.call('patch', f'{API}clients/{customer.pk}/', {'phone': '9999'}, user)
        customer.refresh_from_db()
        self.assertNotEqual(customer.phone, '9999')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApiTicketsVisibilityTestCase(ApiMixin, TestCase):
    """D3 : view_maintenanceticket = tous les tickets ; sans elle, l'intervenant terrain ne voit que les siens."""

    def setUp(self):
        self.worker = account('a_worker', perms.TECHNICIAN_PORTAL_ACCESS, field_worker=True)
        self.own = D.ticket(technician=self.worker.technician_profile)
        self.other = D.planned()

    def listed(self, user, query=''):
        response = self.call('get', f'{API}tickets/{query}', user=user)
        self.assertEqual(response.status_code, 200)
        return {row['id'] for row in response.data['results']}

    def test_reader_sees_every_ticket(self):
        for user in (account('a_reader', perms.TICKET_VIEW),
                     CustomUser.objects.create_user(username='a_vis_admin', password='pass', role='admin')):
            with self.subTest(user=user.username):
                self.assertEqual(self.listed(user), {self.own.pk, self.other.pk})
                self.assertEqual(self.call('get', f'{API}tickets/{self.other.pk}/', user=user).status_code, 200)

    def test_field_worker_sees_only_his_tickets(self):
        self.assertEqual(self.listed(self.worker), {self.own.pk})
        self.assertEqual(self.call('get', f'{API}tickets/{self.own.pk}/', user=self.worker).status_code, 200)
        self.assertEqual(self.call('get', f'{API}tickets/{self.other.pk}/', user=self.worker).status_code, 404)

    def test_without_reading_right_or_portal_nothing_is_visible(self):
        not_field = account('a_nf', perms.TECHNICIAN_PORTAL_ACCESS)
        no_portal = account('a_np', field_worker=True)
        D.ticket(technician=no_portal.technician_profile)
        for user in (not_field, no_portal, account('a_nothing')):
            with self.subTest(user=user.username):
                self.assertEqual(self.listed(user), set())

    def test_technician_filter_needs_view_technician(self):
        technician_id = self.worker.technician_profile.pk
        query = f'?technician={technician_id}'
        self.assertEqual(self.listed(account('a_filter', perms.TICKET_VIEW, perms.TECHNICIAN_VIEW), query),
                         {self.own.pk})
        self.assertEqual(self.listed(account('a_nofilter', perms.TICKET_VIEW), query), {self.own.pk, self.other.pk})

    def test_deleted_or_inactive_user_is_refused(self):
        for values in ({'is_active': False}, {'is_deleted': True, 'deleted_at': timezone.now()}):
            with self.subTest(values=values):
                user = account('a_vis_off', perms.TICKET_VIEW)
                CustomUser.objects.filter(pk=user.pk).update(**values)
                user = CustomUser.objects.get(pk=user.pk)
                self.assertEqual(self.call('get', f'{API}tickets/', user=user).status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApiFieldActionsTestCase(ApiMixin, TestCase):
    """Démarrer, arrêter, ajouter une photo : l'intervenant terrain du ticket, ou qui en a le droit (D3)."""

    ACTIONS = [
        # (action, données, statut quand c'est permis, droit de qui agit sur le ticket d'un autre)
        ('start', None, 200, perms.TICKET_CHANGE),
        ('stop', None, 400, perms.TICKET_CHANGE),  # ticket non démarré : refus métier, après le contrôle d'accès
        ('photos', lambda: {'image': png()}, 201, perms.PHOTO_ADD),
    ]

    def post(self, user, ticket, action, data):
        return self.call('post', f'{API}tickets/{ticket.pk}/{action}/', data, user)

    def test_field_worker_acts_on_his_ticket(self):
        for action, data, expected, _right in self.ACTIONS:
            with self.subTest(action=action):
                worker = account('a_act', perms.TECHNICIAN_PORTAL_ACCESS, field_worker=True)
                ticket = D.ticket(technician=worker.technician_profile)
                self.assertEqual(self.post(worker, ticket, action, data).status_code, expected)

    def test_default_technician_acts_on_his_ticket_only(self):
        for action, data, expected, _right in self.ACTIONS:
            with self.subTest(action=action):
                technician = CustomUser.objects.create_user(username=f'a_t{next(counter)}', password='pass',
                                                            role='technician')
                self.assertEqual(self.post(technician, D.ticket(technician=technician.technician_profile),
                                           action, data).status_code, expected)
                self.assertEqual(self.post(technician, D.planned(), action, data).status_code, 404)

    def test_others_need_the_reading_and_the_action_right(self):
        for action, data, expected, right in self.ACTIONS:
            with self.subTest(action=action, rights='lecture et action'):
                self.assertEqual(self.post(account('a_mgr', perms.TICKET_VIEW, right), D.planned(), action,
                                           data).status_code, expected)
            with self.subTest(action=action, rights='lecture seule'):
                user = account('a_ro', *[p for p in EVERYTHING if p != right])
                self.assertEqual(self.post(user, D.planned(), action, data).status_code, 403)
            with self.subTest(action=action, rights='action sans lecture'):
                self.assertEqual(self.post(account('a_blind', right), D.planned(), action, data).status_code, 404)

    def test_owner_without_portal_or_status_cannot_act(self):
        for action, data, _expected, _right in self.ACTIONS:
            with self.subTest(action=action, missing='permission'):
                worker = account('a_np', field_worker=True)
                ticket = D.ticket(technician=worker.technician_profile)
                self.assertEqual(self.post(worker, ticket, action, data).status_code, 404)

    def test_administrator_and_manager_act_on_any_ticket(self):
        for role in ('admin', 'manager'):
            user = CustomUser.objects.create_user(username=f'a_act_{role}', password='pass', role=role)
            for action, data, expected, _right in self.ACTIONS:
                with self.subTest(role=role, action=action):
                    self.assertEqual(self.post(user, D.planned(), action, data).status_code, expected)

    def test_owner_seen_through_reading_right_but_without_portal_cannot_act(self):
        """Titulaire du ticket qui le voit par view_maintenanceticket, sans l'interface terrain : pas intervenant."""
        for action, data, _expected, right in self.ACTIONS:
            with self.subTest(action=action):
                worker = account('a_own_np', perms.TICKET_VIEW, field_worker=True)
                ticket = D.ticket(technician=worker.technician_profile)
                self.assertEqual(self.post(worker, ticket, action, data).status_code, 403)

    def test_team_member_adds_a_photo(self):
        worker = account('a_team', perms.TECHNICIAN_PORTAL_ACCESS, field_worker=True)
        ticket = D.team_ticket([worker.technician_profile, D.technician()])
        self.assertEqual(self.post(worker, ticket, 'photos', lambda: {'image': png()}).status_code, 201)
        outsider = account('a_team_out', perms.TECHNICIAN_PORTAL_ACCESS, perms.TICKET_VIEW, field_worker=True)
        self.assertEqual(self.post(outsider, ticket, 'photos', lambda: {'image': png()}).status_code, 403)

    def test_reading_photos_follows_ticket_visibility(self):
        worker = account('a_ph', perms.TECHNICIAN_PORTAL_ACCESS, field_worker=True)
        own, other = D.ticket(technician=worker.technician_profile), D.planned()
        self.assertEqual(self.call('get', f'{API}tickets/{own.pk}/photos/', user=worker).status_code, 200)
        self.assertEqual(self.call('get', f'{API}tickets/{other.pk}/photos/', user=worker).status_code, 404)
        reader = account('a_ph_r', perms.TICKET_VIEW)
        self.assertEqual(self.call('get', f'{API}tickets/{other.pk}/photos/', user=reader).status_code, 200)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApiAssignmentTestCase(ApiMixin, TestCase):
    """Choisir ou changer le technicien d'un ticket : maintenance.assign_ticket, comme à l'écran."""

    def test_assignment_needs_assign_ticket(self):
        technician = D.technician()
        editor = account('a_edit', perms.TICKET_VIEW, perms.TICKET_CHANGE)
        ticket = D.ticket()
        response = self.call('patch', f'{API}tickets/{ticket.pk}/', {'technician': technician.pk}, editor)
        self.assertEqual(response.status_code, 403)
        ticket.refresh_from_db()
        self.assertIsNone(ticket.technician)
        assigner = account('a_assign', perms.TICKET_VIEW, perms.TICKET_CHANGE, perms.TICKET_ASSIGN)
        response = self.call('patch', f'{API}tickets/{ticket.pk}/', {'technician': technician.pk}, assigner)
        self.assertEqual(response.status_code, 200)

    def test_other_changes_and_unchanged_technician_need_no_assign(self):
        ticket = D.planned()
        editor = account('a_edit2', perms.TICKET_VIEW, perms.TICKET_CHANGE)
        response = self.call('patch', f'{API}tickets/{ticket.pk}/',
                             {'description': 'Note', 'technician': ticket.technician_id}, editor)
        self.assertEqual(response.status_code, 200)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApiOpenEndpointsTestCase(ApiMixin, TestCase):
    """Interventions du technicien (règle de l'interface terrain, D5) et points d'entrée ouverts à tout connecté."""

    def test_my_interventions_follow_the_field_rule(self):
        url = f'{API}my/interventions/'
        technician = CustomUser.objects.create_user(username='a_my_tech', password='pass', role='technician')
        self.assertEqual(self.call('get', url, user=technician).status_code, 200)
        self.assertEqual(self.call('get', url, user=account('a_my_w', perms.TECHNICIAN_PORTAL_ACCESS,
                                                             field_worker=True)).status_code, 200)
        admin = CustomUser.objects.create_user(username='a_my_admin', password='pass', role='admin')
        for user in (admin, account('a_my_nf', perms.TECHNICIAN_PORTAL_ACCESS), account('a_my_np', field_worker=True)):
            with self.subTest(user=user.username):
                response = self.call('get', url, user=user)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.data, {'detail': 'Réservé aux techniciens.'})
        self.assertEqual(self.call('get', url).status_code, 401)

    def test_login_only_endpoints(self):
        for url in (f'{API}auth/me/', f'{API}ticket-types/'):
            with self.subTest(url=url):
                self.assertEqual(self.call('get', url).status_code, 401)
                for user in (account('a_open'),
                             CustomUser.objects.create_user(username=f'a_open_t{next(counter)}', password='pass',
                                                            role='technician')):
                    self.assertEqual(self.call('get', url, user=user).status_code, 200)
                deleted = account('a_open_del')
                CustomUser.objects.filter(pk=deleted.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call('get', url, user=CustomUser.objects.get(pk=deleted.pk)).status_code, 403)

    def test_calendar_slug_follows_the_field_worker_status(self):
        worker = account('a_slug', field_worker=True)
        self.assertIsNotNone(self.call('get', f'{API}auth/me/', user=worker).data['calendar_slug'])
        self.assertIsNone(self.call('get', f'{API}auth/me/', user=account('a_noslug')).data['calendar_slug'])
        # Ancien technicien : il garde son profil (désactivé), mais n'est plus intervenant terrain.
        former = CustomUser.objects.create_user(username='a_former', password='pass', role='technician')
        former.is_field_worker = False
        former.save()
        former = CustomUser.objects.get(pk=former.pk)
        self.assertFalse(former.is_field_worker)
        self.assertIsNotNone(former.technician_profile)
        self.assertIsNone(self.call('get', f'{API}auth/me/', user=former).data['calendar_slug'])


class ApiDeclarationsTestCase(TestCase):
    """Chaque vue de l'API déclare ses permissions, action par action."""

    def test_undeclared_action_is_refused(self):
        from types import SimpleNamespace
        from api.permissions import ActivePermissions
        root = CustomUser.objects.create_superuser(username='a_undecl', email='u@example.com', password='pass')
        view = SimpleNamespace(action='nouvelle_action', action_permissions={'list': ()})
        request = SimpleNamespace(user=root, method='POST')
        self.assertFalse(ActivePermissions().has_permission(request, view))
        view.action = 'list'
        self.assertTrue(ActivePermissions().has_permission(request, view))

    EXPECTED = {
        'clients': (perms.CLIENT_VIEW, perms.CLIENT_ADD, perms.CLIENT_CHANGE, perms.CLIENT_DELETE, True),
        'buildings': (perms.BUILDING_VIEW, perms.BUILDING_ADD, perms.BUILDING_CHANGE, perms.BUILDING_DELETE, True),
        'equipment-types': (perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD, perms.EQUIPMENT_TYPE_CHANGE,
                            perms.EQUIPMENT_TYPE_DELETE, False),
        'equipments': (perms.EQUIPMENT_VIEW, perms.EQUIPMENT_ADD, perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_DELETE, True),
    }

    def view_class(self, url):
        return resolve(url).func.cls

    def test_inventory_viewsets(self):
        for prefix, (view, add, change, delete, archive) in self.EXPECTED.items():
            with self.subTest(resource=prefix):
                expected = {'list': (view,), 'retrieve': (view,), 'metadata': (view,), 'create': (add, view),
                            'update': (change, view), 'partial_update': (change, view), 'destroy': (delete, view)}
                if archive:
                    expected.update({'archive': (change, view), 'restore': (change, view)})
                cls = self.view_class(f'{API}{prefix}/')
                self.assertEqual(cls.action_permissions, expected)
                self.assertEqual(cls.required_permissions, tuple(sorted({view, add, change, delete})))

    def test_technicians_and_tickets(self):
        cls = self.view_class(f'{API}technicians/')
        self.assertEqual(cls.action_permissions, {action: (perms.TECHNICIAN_VIEW,)
                                                  for action in ('list', 'retrieve', 'metadata')})
        cls = self.view_class(f'{API}tickets/')
        self.assertEqual(cls.action_permissions, {
            'list': (), 'retrieve': (), 'metadata': (), 'start': (), 'stop': (), 'photos': (),
            'create': (perms.TICKET_ADD, perms.TICKET_VIEW),
            'update': (perms.TICKET_CHANGE, perms.TICKET_VIEW), 'partial_update': (perms.TICKET_CHANGE, perms.TICKET_VIEW),
            'destroy': (perms.TICKET_DELETE, perms.TICKET_VIEW),
        })
        self.assertEqual(cls.field_action_permissions, {'start': perms.TICKET_CHANGE, 'stop': perms.TICKET_CHANGE,
                                                        'photos': perms.PHOTO_ADD})

    def test_open_views(self):
        self.assertEqual(self.view_class(f'{API}auth/me/').required_permissions, ())
        self.assertEqual(self.view_class(f'{API}ticket-types/').required_permissions, ())
        my = self.view_class(f'{API}my/interventions/')
        self.assertEqual(my.required_permissions, (perms.TECHNICIAN_PORTAL_ACCESS,))
        self.assertTrue(my.requires_field_worker)
