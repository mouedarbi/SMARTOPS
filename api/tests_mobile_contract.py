"""
Fichier : tests_mobile_contract.py
Projet : SMARTOPS (Core Application)
Application : api
Description : Non-régression du contrat lu par l'application mobile, figé avant le passage aux permissions
              Django : claim `role` du jeton JWT (y compris après rafraîchissement), réponse de
              /api/v1/auth/me/ et accès à /api/v1/my/interventions/. `role` ne vaut jamais autre chose
              que 'admin', 'manager' ou 'technician'.
"""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.calendars import get_technician_calendar
from maintenance.models import MaintenanceTicket, Technician

ROLES = ('admin', 'manager', 'technician')
# Claims du jeton d'accès : ceux de simplejwt et le rôle SMARTOPS, rien d'autre.
ACCESS_CLAIMS = {'token_type', 'exp', 'iat', 'jti', 'user_id', 'role'}
REFUSED = {'detail': 'Réservé aux techniciens.'}


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MobileContractTestCase(TestCase):

    def setUp(self):
        self.users = {
            role: CustomUser.objects.create_user(
                username=f'mobile_{role}', password='pass', role=role, email=f'{role}@mobile.test',
                first_name=f'Prénom {role}', last_name=f'Nom {role}',
            )
            for role in ROLES
        }
        # Superutilisateur tel qu'il existe aujourd'hui en production : rôle « admin ».
        self.users['superuser'] = CustomUser.objects.create_superuser(
            username='mobile_root', password='pass', email='root@mobile.test', role='admin',
        )
        self.api = APIClient()

    def tokens(self, username):
        response = self.api.post('/api/v1/auth/token/', {'username': username, 'password': 'pass'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def authenticate(self, username):
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tokens(username)['access']}")

    def expected_role(self, key):
        return 'admin' if key == 'superuser' else key

    # --- Jeton JWT ---

    def test_access_token_role_claim(self):
        for key, user in self.users.items():
            with self.subTest(account=key):
                token = AccessToken(self.tokens(user.username)['access'])
                self.assertEqual(token['role'], self.expected_role(key))
                self.assertIn(token['role'], ROLES)
                self.assertEqual(set(token.payload), ACCESS_CLAIMS)

    def test_refreshed_access_token_keeps_role_claim(self):
        for key, user in self.users.items():
            with self.subTest(account=key):
                refresh = self.tokens(user.username)['refresh']
                response = self.api.post('/api/v1/auth/token/refresh/', {'refresh': refresh})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                token = AccessToken(response.data['access'])
                self.assertEqual(token['role'], self.expected_role(key))
                self.assertEqual(set(token.payload), ACCESS_CLAIMS)

    # --- /api/v1/auth/me/ ---

    def test_me_response(self):
        for key, user in self.users.items():
            with self.subTest(account=key):
                self.authenticate(user.username)
                response = self.api.get('/api/v1/auth/me/')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                calendar_slug = (get_technician_calendar(user.technician_profile).slug
                                 if key == 'technician' else None)
                self.assertEqual(response.json(), {
                    'id': user.pk, 'username': user.username, 'email': user.email,
                    'first_name': user.first_name, 'last_name': user.last_name,
                    'role': self.expected_role(key), 'calendar_slug': calendar_slug,
                })

    def test_me_calendar_slug_is_set_for_technician(self):
        self.authenticate('mobile_technician')
        self.assertTrue(self.api.get('/api/v1/auth/me/').json()['calendar_slug'])

    # --- /api/v1/my/interventions/ ---

    def test_my_interventions_technician_gets_own_tickets(self):
        technician = self.users['technician'].technician_profile
        other = CustomUser.objects.create_user(username='mobile_other', password='pass', role='technician')
        customer = Client.objects.create(name='Client Mobile', address='1 rue')
        site = Building.objects.create(client=customer, name='Site Mobile', address='1 rue')
        kind = EquipmentType.objects.create(name='Porte')
        equipment = Equipment.objects.create(building=site, name='Porte M', serial_number='MOB-1',
                                             equipment_type=kind, installed_at=timezone.localdate())
        start = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
        own = MaintenanceTicket.objects.create(equipment=equipment, type='maintenance', technician=technician,
                                               planned_start=start, planned_end=start + timedelta(hours=1))
        MaintenanceTicket.objects.create(equipment=equipment, type='maintenance',
                                         technician=other.technician_profile,
                                         planned_start=start, planned_end=start + timedelta(hours=1))
        self.authenticate('mobile_technician')
        for query in ('', '?range=today', '?range=week'):
            with self.subTest(query=query):
                response = self.api.get(f'/api/v1/my/interventions/{query}')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual([ticket['id'] for ticket in response.data], [own.pk])

    def test_my_interventions_refused_to_non_technicians(self):
        for key in ('admin', 'manager', 'superuser'):
            with self.subTest(account=key):
                self.authenticate(self.users[key].username)
                response = self.api.get('/api/v1/my/interventions/')
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(response.json(), REFUSED)

    def test_my_interventions_technician_without_profile(self):
        Technician.objects.filter(user=self.users['technician']).delete()
        self.authenticate('mobile_technician')
        response = self.api.get('/api/v1/my/interventions/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json(), {'detail': 'Profil technicien introuvable.'})

    def test_my_interventions_requires_authentication(self):
        self.assertEqual(self.api.get('/api/v1/my/interventions/').status_code, status.HTTP_401_UNAUTHORIZED)
