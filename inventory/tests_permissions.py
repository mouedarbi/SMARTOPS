"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : inventory
Description : Phase 3 du chantier « Permissions » : écrans de l'inventaire sous permissions Django.
              Protocole § 6.1 pour chaque route et chaque méthode (anonyme, sans droit, droit individuel, droit via
              un groupe, superutilisateur, compte inactif ou supprimé, groupes par défaut), vues publiques (rapport
              et QR code), et rendu des boutons, liens et sections selon les permissions (présence et absence).
"""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.models import MaintenanceTicket

LOGIN = '/auth/login/'

INVENTORY_PERMISSIONS = (
    perms.CLIENT_VIEW, perms.CLIENT_ADD, perms.CLIENT_CHANGE, perms.CLIENT_DELETE,
    perms.BUILDING_VIEW, perms.BUILDING_ADD, perms.BUILDING_CHANGE, perms.BUILDING_DELETE,
    perms.EQUIPMENT_VIEW, perms.EQUIPMENT_ADD, perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_DELETE,
    perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD, perms.EQUIPMENT_TYPE_CHANGE, perms.EQUIPMENT_TYPE_DELETE,
    perms.EQUIPMENT_TYPE_FIELD_ADD,
)


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def bare_user(username, *labels):
    """Compte sans aucun groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=username, password='pass', role='technician')
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in labels])
    return user


class InventoryData:
    """Fabrique d'objets : chaque appel crée des objets neufs (les POST modifient l'état)."""

    counter = 0

    @classmethod
    def next(cls):
        cls.counter += 1
        return cls.counter

    @classmethod
    def client(cls, status='client'):
        n = cls.next()
        return Client.objects.create(name=f'Client {n}', status=status, address='Rue 1', contact_name='C',
                                     email=f'c{n}@example.com')

    @classmethod
    def building(cls):
        return Building.objects.create(client=cls.client(), name=f'Lieu {cls.next()}', address='Rue 1')

    @classmethod
    def equipment_type(cls):
        return EquipmentType.objects.create(name=f'Type {cls.next()}')

    @classmethod
    def equipment(cls):
        n = cls.next()
        return Equipment.objects.create(building=cls.building(), name=f'Appareil {n}',
                                        equipment_type=cls.equipment_type(), serial_number=f'SN-P3-{n}',
                                        installed_at='2024-01-01')


D = InventoryData

# (nom, méthode, fabrique d'URL, permissions exigées, statut si autorisé)
ROUTES = [
    ('client_list', 'get', lambda: reverse('client_list'), (perms.CLIENT_VIEW,), 200),
    # Q1 (phase 4) : un écran exige aussi la lecture de ce qu'il liste (doublons), charge, ou de la page où il ramène.
    ('client_create', 'get', lambda: reverse('client_create'), (perms.CLIENT_ADD, perms.CLIENT_VIEW), 200),
    ('client_create', 'post', lambda: reverse('client_create'), (perms.CLIENT_ADD, perms.CLIENT_VIEW), 200),
    ('lead_list', 'get', lambda: reverse('lead_list'), (perms.CLIENT_VIEW,), 200),
    ('lead_create', 'get', lambda: reverse('lead_create'), (perms.CLIENT_ADD, perms.CLIENT_VIEW), 200),
    ('lead_create', 'post', lambda: reverse('lead_create'), (perms.CLIENT_ADD, perms.CLIENT_VIEW), 200),
    ('client_status', 'post', lambda: reverse('client_status', args=[D.client('lead').pk, 'prospect']),
     (perms.CLIENT_CHANGE, perms.CLIENT_VIEW), 302),
    ('client_detail', 'get', lambda: reverse('client_detail', args=[D.client().pk]), (perms.CLIENT_VIEW,), 200),
    ('client_update', 'get', lambda: reverse('client_update', args=[D.client().pk]),
     (perms.CLIENT_CHANGE, perms.CLIENT_VIEW), 200),
    ('client_update', 'post', lambda: reverse('client_update', args=[D.client().pk]),
     (perms.CLIENT_CHANGE, perms.CLIENT_VIEW), 200),
    ('client_archive', 'post', lambda: reverse('client_archive', args=[D.client().pk]),
     (perms.CLIENT_CHANGE, perms.CLIENT_VIEW), 302),
    ('client_restore', 'post', lambda: reverse('client_restore', args=[D.client().pk]),
     (perms.CLIENT_CHANGE, perms.CLIENT_VIEW), 302),
    ('building_list', 'get', lambda: reverse('building_list'), (perms.BUILDING_VIEW,), 200),
    ('building_create', 'get', lambda: f"{reverse('building_create')}?client={D.client().pk}",
     (perms.BUILDING_ADD, perms.BUILDING_VIEW, perms.CLIENT_VIEW), 200),
    ('building_create', 'post', lambda: f"{reverse('building_create')}?client={D.client().pk}",
     (perms.BUILDING_ADD, perms.BUILDING_VIEW, perms.CLIENT_VIEW), 200),
    ('building_detail', 'get', lambda: reverse('building_detail', args=[D.building().pk]), (perms.BUILDING_VIEW,), 200),
    ('building_update', 'get', lambda: reverse('building_update', args=[D.building().pk]),
     (perms.BUILDING_CHANGE, perms.BUILDING_VIEW), 200),
    ('building_update', 'post', lambda: reverse('building_update', args=[D.building().pk]),
     (perms.BUILDING_CHANGE, perms.BUILDING_VIEW), 200),
    ('building_labels', 'get', lambda: reverse('building_labels', args=[D.building().pk]),
     (perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW), 200),
    ('building_archive', 'post', lambda: reverse('building_archive', args=[D.building().pk]),
     (perms.BUILDING_CHANGE, perms.BUILDING_VIEW), 302),
    ('building_restore', 'post', lambda: reverse('building_restore', args=[D.building().pk]),
     (perms.BUILDING_CHANGE, perms.BUILDING_VIEW), 302),
    ('equipment_list', 'get', lambda: reverse('equipment_list'), (perms.EQUIPMENT_VIEW,), 200),
    ('equipment_create', 'get', lambda: f"{reverse('equipment_create')}?building={D.building().pk}",
     (perms.EQUIPMENT_ADD, perms.EQUIPMENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_TYPE_VIEW), 200),
    ('equipment_create', 'post', lambda: f"{reverse('equipment_create')}?building={D.building().pk}",
     (perms.EQUIPMENT_ADD, perms.EQUIPMENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_TYPE_VIEW), 200),
    ('equipment_detail', 'get', lambda: reverse('equipment_detail', args=[D.equipment().pk]),
     (perms.EQUIPMENT_VIEW,), 200),
    ('equipment_label', 'get', lambda: reverse('equipment_label', args=[D.equipment().pk]),
     (perms.EQUIPMENT_VIEW,), 200),
    ('equipment_archive', 'post', lambda: reverse('equipment_archive', args=[D.equipment().pk]),
     (perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_VIEW), 302),
    ('equipment_restore', 'post', lambda: reverse('equipment_restore', args=[D.equipment().pk]),
     (perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_VIEW), 302),
    ('equipment_type_list', 'get', lambda: reverse('equipment_type_list'), (perms.EQUIPMENT_TYPE_VIEW,), 200),
    # Un POST invalide réaffiche la liste des types : il exige donc aussi de pouvoir la voir.
    ('equipment_type_list', 'post', lambda: reverse('equipment_type_list'),
     (perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD), 200),
    ('equipment_type_detail', 'get', lambda: reverse('equipment_type_detail', args=[D.equipment_type().pk]),
     (perms.EQUIPMENT_TYPE_VIEW,), 200),
    # Un POST invalide réaffiche la fiche du type et ses champs : il exige donc aussi de pouvoir la voir.
    ('equipment_type_detail', 'post', lambda: reverse('equipment_type_detail', args=[D.equipment_type().pk]),
     (perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_FIELD_ADD), 200),
]


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class InventoryViewsAccessTestCase(TestCase):
    """§ 6.1 pour chaque route et chaque méthode des écrans de l'inventaire."""

    def call(self, method, url, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return getattr(self.client, method)(url)

    def assertSentToLogin(self, response, url):
        self.assertEqual(response.status_code, 302)
        parts = urlsplit(response.url)
        self.assertEqual(parts.path, LOGIN)
        self.assertEqual(parse_qs(parts.query)['next'], [url])

    def assertAllowed(self, name, method, url, expected, user):
        response = self.call(method, url, user)
        self.assertEqual(response.status_code, expected, f'{method.upper()} {url}')
        if expected == 302:
            self.assertFalse(response.url.startswith(LOGIN), response.url)

    def routes(self):
        for name, method, make_url, required, expected in ROUTES:
            yield f'{name} {method.upper()}', name, method, make_url, required, expected

    def test_anonymous_is_sent_to_login(self):
        for label, _name, method, make_url, _required, _expected in self.routes():
            with self.subTest(route=label):
                url = make_url()
                self.assertSentToLogin(self.call(method, url), url)

    def test_without_one_required_permission_gets_403(self):
        """Toutes les permissions de l'inventaire sauf UNE de celles exigées : 403, pour chacune."""
        for label, _name, method, make_url, required, _expected in self.routes():
            for missing in required:
                with self.subTest(route=label, missing=missing):
                    user = bare_user(f'i_none_{D.next()}', *[p for p in INVENTORY_PERMISSIONS if p != missing])
                    self.assertEqual(self.call(method, make_url(), user).status_code, 403)

    def test_individual_permissions(self):
        for label, name, method, make_url, required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(name, method, make_url(), expected, bare_user(f'i_ind_{D.next()}', *required))

    def test_permissions_through_a_group(self):
        for label, name, method, make_url, required, expected in self.routes():
            with self.subTest(route=label):
                group = Group.objects.create(name=f'Groupe {D.next()}')
                group.permissions.add(*[permission(p) for p in required])
                user = bare_user(f'i_grp_{D.next()}')
                user.groups.add(group)
                self.assertAllowed(name, method, make_url(), expected, user)

    def test_superuser(self):
        root = CustomUser.objects.create_superuser(username='i_root', email='root@example.com', password='pass')
        for label, name, method, make_url, _required, expected in self.routes():
            with self.subTest(route=label):
                self.assertAllowed(name, method, make_url(), expected, root)

    def test_inactive_or_deleted_user_with_permissions_is_refused(self):
        for label, _name, method, make_url, required, _expected in self.routes():
            with self.subTest(route=label, account='inactif'):
                user = bare_user(f'i_off_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                response = self.call(method, make_url(), user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(route=label, account='supprimé'):
                user = bare_user(f'i_del_{D.next()}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(method, make_url(), user).status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        admin = CustomUser.objects.create_user(username='i_admin', password='pass', role='admin')
        manager = CustomUser.objects.create_user(username='i_manager', password='pass', role='manager')
        tech = CustomUser.objects.create_user(username='i_tech', password='pass', role='technician')
        for label, name, method, make_url, _required, expected in self.routes():
            for user in (admin, manager):
                with self.subTest(route=label, role=user.role):
                    self.assertAllowed(name, method, make_url(), expected, user)
            with self.subTest(route=label, role='technician'):
                self.assertEqual(self.call(method, make_url(), tech).status_code, 403)

    def test_state_changing_views_still_require_post(self):
        user = CustomUser.objects.create_superuser(username='i_get', email='g@example.com', password='pass')
        for label, name, method, make_url, _required, _expected in self.routes():
            if name in ('client_status', 'client_archive', 'client_restore', 'building_archive', 'building_restore',
                        'equipment_archive', 'equipment_restore'):
                with self.subTest(route=name):
                    self.assertEqual(self.call('get', make_url(), user).status_code, 405)

    def test_required_permissions_are_declared(self):
        from django.urls import resolve
        expected = {}
        for _label, name, method, make_url, required, _status in self.routes():
            expected.setdefault(name, {})[method.upper()] = tuple(sorted(required))
        for name, by_method in expected.items():
            with self.subTest(view=name):
                view = resolve(urlsplit(ROUTES[[r[0] for r in ROUTES].index(name)][2]()).path).func
                every = tuple(sorted({p for required in by_method.values() for p in required}))
                self.assertEqual(view.required_permissions, every)
                if len(set(by_method.values())) > 1:  # permissions différentes selon la méthode (D8)
                    for method_name, required in by_method.items():
                        self.assertEqual(tuple(sorted(view.required_permissions_by_method[method_name])), required)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DemoAccountsTestCase(TestCase):
    """Jeu de démonstration (populate_data) : chaque compte créé avec un rôle reçoit le groupe de ce rôle (P1)."""

    def test_demo_accounts_get_the_group_of_their_role(self):
        from inventory.populate_data import run_population
        run_population()
        accounts = CustomUser.objects.filter(username__in=['admin_belgique', 'manager_1', 'manager_2']
                                             + [f'technicien_{i}' for i in range(1, 21)])
        self.assertEqual(accounts.count(), 23)
        for user in accounts:
            with self.subTest(user=user.username):
                self.assertEqual(list(user.groups.values_list('name', flat=True)), [perms.ROLE_GROUPS[user.role]])
        self.client.force_login(CustomUser.objects.get(username='manager_1'))
        self.assertEqual(self.client.get(reverse('client_list')).status_code, 200)
        self.client.force_login(CustomUser.objects.get(username='technicien_1'))
        self.assertEqual(self.client.get(reverse('client_list')).status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class InventoryPublicViewsTestCase(TestCase):
    """Rapport public et QR code : publics (liste blanche D11), pour un anonyme comme pour un connecté sans droit."""

    def test_public_report_and_qrcode_need_no_login(self):
        equipment = D.equipment()
        tech = CustomUser.objects.create_user(username='i_pub_tech', password='pass', role='technician')
        for user in (None, tech):
            for name in ('equipment_public_report', 'equipment_public_report_alt', 'equipment_qrcode_svg'):
                with self.subTest(view=name, user=getattr(user, 'username', 'anonyme')):
                    self.client.logout()
                    if user is not None:
                        self.client.force_login(user)
                    response = self.client.get(reverse(name, args=[equipment.serial_number]))
                    self.assertEqual(response.status_code, 200)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class InventoryScreensElementsTestCase(TestCase):
    """
    Boutons, liens et sections des écrans de l'inventaire : affichés si et seulement si l'utilisateur a la permission
    de la page visée ou de l'action (§ 6.1, éléments d'interface : présence ET absence).
    """

    def setUp(self):
        self.lead = D.client('lead')
        self.equipment = D.equipment()
        self.building = self.equipment.building
        self.customer = self.building.client
        self.etype = self.equipment.equipment_type
        tech = CustomUser.objects.create_user(username='i_el_tech', password='pass', role='technician')
        now = timezone.now()
        self.ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=tech.technician_profile,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1))

    def elements(self):
        """(page, permissions de la page, élément, marqueur dans le HTML, permissions qui font apparaître l'élément)"""
        c, b, e, t, lead = self.customer, self.building, self.equipment, self.etype, self.lead
        client_detail = reverse('client_detail', args=[c.pk])
        lead_detail = reverse('client_detail', args=[lead.pk])
        building_detail = reverse('building_detail', args=[b.pk])
        equipment_detail = reverse('equipment_detail', args=[e.pk])
        return [
            (reverse('client_list'), (perms.CLIENT_VIEW,), 'nouveau client',
             f'href="{reverse("client_create")}"', (perms.CLIENT_ADD,)),
            (reverse('client_list'), (perms.CLIENT_VIEW,), 'modifier un client',
             f'href="{reverse("client_update", args=[c.pk])}"', (perms.CLIENT_CHANGE,)),
            (reverse('lead_list'), (perms.CLIENT_VIEW,), 'nouveau lead',
             f'href="{reverse("lead_create")}"', (perms.CLIENT_ADD,)),
            (client_detail, (perms.CLIENT_VIEW,), 'modifier le client',
             f'href="{reverse("client_update", args=[c.pk])}"', (perms.CLIENT_CHANGE,)),
            (client_detail, (perms.CLIENT_VIEW,), 'archiver le client',
             f'action="{reverse("client_archive", args=[c.pk])}"', (perms.CLIENT_CHANGE,)),
            (lead_detail, (perms.CLIENT_VIEW,), 'changer le statut du lead',
             f'action="{reverse("client_status", args=[lead.pk, "prospect"])}"', (perms.CLIENT_CHANGE,)),
            (client_detail, (perms.CLIENT_VIEW,), 'onglet des lieux', 'id="sites-tab"', (perms.BUILDING_VIEW,)),
            (client_detail, (perms.CLIENT_VIEW,), 'lieux du client',
             f'href="{building_detail}"', (perms.BUILDING_VIEW,)),
            # Dans l'onglet des lieux du client : il faut aussi pouvoir le voir.
            (client_detail, (perms.CLIENT_VIEW,), 'ajouter un lieu',
             f'href="{reverse("building_create")}?client={c.pk}"', (perms.BUILDING_VIEW, perms.BUILDING_ADD)),
            (client_detail, (perms.CLIENT_VIEW,), 'modifier un lieu du client',
             f'href="{reverse("building_update", args=[b.pk])}"', (perms.BUILDING_VIEW, perms.BUILDING_CHANGE)),
            (reverse('building_list'), (perms.BUILDING_VIEW,), 'client d\'un lieu',
             f'href="{client_detail}"', (perms.CLIENT_VIEW,)),
            (reverse('building_list'), (perms.BUILDING_VIEW,), 'modifier un lieu',
             f'href="{reverse("building_update", args=[b.pk])}"', (perms.BUILDING_CHANGE,)),
            (building_detail, (perms.BUILDING_VIEW,), 'client du lieu',
             f'href="{client_detail}"', (perms.CLIENT_VIEW,)),
            (building_detail, (perms.BUILDING_VIEW,), 'planche d\'étiquettes',
             f'href="{reverse("building_labels", args=[b.pk])}"', (perms.EQUIPMENT_VIEW,)),
            (building_detail, (perms.BUILDING_VIEW,), 'modifier le lieu',
             f'href="{reverse("building_update", args=[b.pk])}"', (perms.BUILDING_CHANGE,)),
            (building_detail, (perms.BUILDING_VIEW,), 'archiver le lieu',
             f'action="{reverse("building_archive", args=[b.pk])}"', (perms.BUILDING_CHANGE,)),
            # Dans la section des appareils du lieu : il faut aussi pouvoir la voir.
            (building_detail, (perms.BUILDING_VIEW,), 'ajouter un appareil',
             f'href="{reverse("equipment_create")}?building={b.pk}"',
             (perms.EQUIPMENT_VIEW, perms.EQUIPMENT_ADD, perms.EQUIPMENT_TYPE_VIEW)),
            (building_detail, (perms.BUILDING_VIEW,), 'appareils du lieu',
             f'href="{equipment_detail}"', (perms.EQUIPMENT_VIEW,)),
            (reverse('equipment_list'), (perms.EQUIPMENT_VIEW,), 'lieu d\'un appareil',
             f'href="{building_detail}"', (perms.BUILDING_VIEW,)),
            (reverse('equipment_list'), (perms.EQUIPMENT_VIEW,), 'client d\'un appareil',
             f'href="{client_detail}"', (perms.CLIENT_VIEW,)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'lieu de l\'appareil',
             f'href="{building_detail}"', (perms.BUILDING_VIEW,)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'client de l\'appareil',
             f'href="{client_detail}"', (perms.CLIENT_VIEW,)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'ajouter un appareil au lieu',
             f'href="{reverse("equipment_create")}?building={b.pk}"',
             (perms.EQUIPMENT_ADD, perms.BUILDING_VIEW, perms.EQUIPMENT_TYPE_VIEW)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'archiver l\'appareil',
             f'action="{reverse("equipment_archive", args=[e.pk])}"', (perms.EQUIPMENT_CHANGE,)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'historique des interventions',
             'data-section="equipment-tickets"', (perms.TICKET_VIEW,)),
            (equipment_detail, (perms.EQUIPMENT_VIEW,), 'lien vers une intervention',
             f'href="{reverse("ticket_detail", args=[self.ticket.pk])}"', (perms.TICKET_VIEW,)),
            (reverse('equipment_type_list'), (perms.EQUIPMENT_TYPE_VIEW,), 'création d\'un type',
             f'action="{reverse("equipment_type_list")}"', (perms.EQUIPMENT_TYPE_ADD,)),
            (reverse('equipment_type_detail', args=[t.pk]), (perms.EQUIPMENT_TYPE_VIEW,), 'ajout d\'un champ',
             f'action="{reverse("equipment_type_detail", args=[t.pk])}"', (perms.EQUIPMENT_TYPE_FIELD_ADD,)),
        ]

    def render(self, url, *labels):
        user = bare_user(f'i_el_{D.next()}', *labels)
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

    def test_default_groups_see_every_element_as_today(self):
        for role in ('admin', 'manager'):
            user = CustomUser.objects.create_user(username=f'i_el_{role}', password='pass', role=role)
            self.client.force_login(user)
            for page, _page_perms, label, marker, _needed in self.elements():
                with self.subTest(role=role, element=label):
                    response = self.client.get(page)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(marker, response.content.decode())
