"""
Fichier : tests_temporary.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Droits temporaires (décision D14, CONCEPTION_D14.md § 8, tests 1 à 14) : période semi-ouverte,
              révocation, comptes inactifs ou supprimés, groupe suivi, contraintes, service (règles,
              traçabilité), D5 inchangé, Q3 (droits permanents seulement), Q5 étendue, has_module_perms,
              admin en lecture seule, indépendance vis-à-vis de celui qui a accordé.
              L'heure est simulée en remplaçant django.utils.timezone.now le temps d'une vérification.
"""

from contextlib import contextmanager
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser, PermissionChange, TemporaryGrant
from accounts.rights import RightsError

SECOND = timedelta(seconds=1)
MICROSECOND = timedelta(microseconds=1)


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def fresh(user):
    return CustomUser.objects.get(pk=user.pk)


@contextmanager
def at(moment):
    with mock.patch('django.utils.timezone.now', return_value=moment):
        yield


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TemporaryGrantTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='t_root', email='root@example.com', password='pass')
        self.admin = CustomUser.objects.create_user(username='t_admin', password='pass', role='admin', is_staff=True)
        self.manager = CustomUser.objects.create_user(username='t_manager', password='pass', role='manager')
        self.tech = CustomUser.objects.create_user(username='t_tech', password='pass', role='technician')
        self.crew = Group.objects.create(name='Équipe temporaire')
        self.crew.permissions.add(permission(perms.CLIENT_VIEW))
        self.now = timezone.now()
        self.start = self.now + timedelta(hours=1)
        self.end = self.now + timedelta(hours=3)

    def grant(self, actor=None, user=None, start=None, end=None, **what):
        return rights.grant_temporary(actor or self.admin, user or self.tech, starts_at=start or self.start,
                                      ends_at=end or self.end, reason='Remplacement pendant un congé', **what)

    def has(self, label, moment, user=None):
        """has_perm et get_all_permissions à l'instant `moment`, sur un utilisateur relu (cache vide)."""
        with at(moment):
            reloaded = fresh(user or self.tech)
            in_all = label in reloaded.get_all_permissions()
            self.assertEqual(reloaded.has_perm(label), in_all)
            return in_all

    # 1, 2, 3 — avant, pendant, après ; bornes exactes de la période semi-ouverte
    def test_period_is_half_open(self):
        self.grant(permission=perms.CLIENT_VIEW)
        self.assertFalse(self.has(perms.CLIENT_VIEW, self.start - SECOND))
        self.assertTrue(self.has(perms.CLIENT_VIEW, self.start))
        self.assertTrue(self.has(perms.CLIENT_VIEW, self.start + timedelta(hours=1)))
        self.assertTrue(self.has(perms.CLIENT_VIEW, self.end - MICROSECOND))
        self.assertFalse(self.has(perms.CLIENT_VIEW, self.end))
        self.assertFalse(self.has(perms.CLIENT_VIEW, self.end + timedelta(days=1)))

    def test_object_level_checks_get_nothing(self):
        self.grant(permission=perms.CLIENT_VIEW)
        with at(self.start + timedelta(hours=1)):
            reloaded = fresh(self.tech)
            self.assertTrue(reloaded.has_perm(perms.CLIENT_VIEW))
            self.assertFalse(reloaded.has_perm(perms.CLIENT_VIEW, obj=self.crew))
            self.assertNotIn(perms.CLIENT_VIEW, reloaded.get_all_permissions(obj=self.crew))

    # 4 — révocation anticipée
    def test_early_revocation_takes_effect_at_once(self):
        grant = self.grant(permission=perms.CLIENT_VIEW)
        middle = self.start + timedelta(hours=1)
        self.assertTrue(self.has(perms.CLIENT_VIEW, middle))
        with at(middle):
            rights.revoke_temporary(fresh(self.admin), grant)
        self.assertFalse(self.has(perms.CLIENT_VIEW, middle))
        self.assertFalse(self.has(perms.CLIENT_VIEW, self.end - SECOND))

    # 5 — compte inactif ou supprimé
    def test_inactive_or_deleted_user_gets_nothing(self):
        self.grant(permission=perms.CLIENT_VIEW)
        middle = self.start + timedelta(hours=1)
        CustomUser.objects.filter(pk=self.tech.pk).update(is_active=False)
        self.assertFalse(self.has(perms.CLIENT_VIEW, middle))
        CustomUser.objects.filter(pk=self.tech.pk).update(is_active=True, is_deleted=True,
                                                          deleted_at=self.now)
        self.assertFalse(self.has(perms.CLIENT_VIEW, middle))

    # 6 — un groupe accordé temporairement suit les modifications du groupe
    def test_group_grant_follows_the_group(self):
        self.grant(group=self.crew)
        middle = self.start + timedelta(hours=1)
        self.assertTrue(self.has(perms.CLIENT_VIEW, middle))
        self.assertFalse(self.has(perms.BUILDING_VIEW, middle))
        self.crew.permissions.add(permission(perms.BUILDING_VIEW))
        self.crew.permissions.remove(permission(perms.CLIENT_VIEW))
        self.assertTrue(self.has(perms.BUILDING_VIEW, middle))
        self.assertFalse(self.has(perms.CLIENT_VIEW, middle))

    # 7 — contraintes en base
    def test_database_constraints(self):
        base = {'user': self.tech, 'starts_at': self.start, 'ends_at': self.end, 'reason': 'Motif',
                'granted_by': self.admin}
        cases = {
            'ni groupe ni permission': {},
            'groupe et permission': {'group': self.crew, 'permission': permission(perms.CLIENT_VIEW)},
            'fin égale au début': {'group': self.crew, 'ends_at': self.start},
            'fin avant le début': {'group': self.crew, 'ends_at': self.start - SECOND},
            'motif vide': {'group': self.crew, 'reason': ''},
        }
        for name, values in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    TemporaryGrant.objects.create(**{**base, **values})
        self.assertFalse(TemporaryGrant.objects.exists())

    # 8 — service : refus et traçabilité
    def test_service_refusals(self):
        with self.assertRaises(RightsError):  # à soi-même
            self.grant(actor=fresh(self.admin), user=self.admin, permission=perms.CLIENT_VIEW)
        with self.assertRaises(RightsError):  # sans manage_user_permissions
            self.grant(actor=fresh(self.manager), permission=perms.CLIENT_VIEW)
        with_delete = Group.objects.create(name='Avec suppression')
        with_delete.permissions.add(permission(perms.CLIENT_VIEW), permission(perms.TICKET_DELETE))
        with self.assertRaises(RightsError):  # groupe dont il ne possède pas toutes les permissions
            self.grant(actor=fresh(self.admin), group=with_delete)
        with self.assertRaises(RightsError):  # permission qu'il ne possède pas
            self.grant(actor=fresh(self.admin), permission=perms.TICKET_DELETE)
        self.assertFalse(TemporaryGrant.objects.exists())

    def test_grant_and_revocation_are_recorded(self):
        grant = self.grant(actor=fresh(self.admin), group=self.crew)
        rights.revoke_temporary(fresh(self.root), grant)
        changes = PermissionChange.objects.filter(kind=PermissionChange.TEMPORARY_GRANT, user=self.tech)
        self.assertEqual(sorted((c.action, c.actor_label, c.group_id) for c in changes), sorted([
            (PermissionChange.ADDED, 't_admin', self.crew.pk),
            (PermissionChange.REMOVED, 't_root', self.crew.pk),
        ]))
        for change in changes:
            self.assertIn('Équipe temporaire', change.value)
            self.assertIn(timezone.localtime(self.end).strftime('%d/%m/%Y %H:%M'), change.value)

    def test_revocation_is_final_and_reserved(self):
        grant = self.grant(permission=perms.CLIENT_VIEW)
        with self.assertRaises(RightsError):  # sans manage_user_permissions
            rights.revoke_temporary(fresh(self.manager), grant)
        own = self.grant(actor=fresh(self.root), user=self.admin, permission=perms.TICKET_DELETE)
        with self.assertRaises(RightsError):  # pas sur ses propres droits
            rights.revoke_temporary(fresh(self.admin), own)
        rights.revoke_temporary(fresh(self.admin), grant)
        with self.assertRaises(RightsError):  # déjà révoquée
            rights.revoke_temporary(fresh(self.root), grant)
        grant.refresh_from_db()
        self.assertEqual(grant.revoked_by, self.admin)

    # 9 — D5 : le rôle publié ne change pas
    def test_role_is_unchanged_for_a_temporary_manager(self):
        self.grant(group=Group.objects.get(name=perms.GROUP_MANAGER), start=self.now - SECOND,
                   end=self.now + timedelta(hours=2))
        self.assertTrue(fresh(self.tech).has_perm(perms.DASHBOARD_VIEW))
        api = APIClient()
        response = api.post('/api/v1/auth/token/', {'username': 't_tech', 'password': 'pass'})
        self.assertEqual(AccessToken(response.data['access'])['role'], 'technician')
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(api.get('/api/v1/auth/me/').json()['role'], 'technician')
        self.assertEqual(api.get('/api/v1/my/interventions/').status_code, 200)
        self.assertEqual(fresh(self.tech).role, 'technician')

    # 10 — Q3 : seuls les droits permanents de celui qui accorde comptent
    def test_only_permanent_rights_of_the_grantor_count(self):
        # Une permission détenue seulement temporairement ne se transmet pas (ni temporairement, ni durablement).
        TemporaryGrant.objects.create(user=self.admin, permission=permission(perms.TICKET_DELETE),
                                      starts_at=self.now - SECOND, ends_at=self.now + timedelta(hours=2),
                                      reason='Test', granted_by=self.root)
        self.assertTrue(fresh(self.admin).has_perm(perms.TICKET_DELETE))
        with self.assertRaises(RightsError):
            self.grant(actor=fresh(self.admin), permission=perms.TICKET_DELETE)
        with self.assertRaises(RightsError):
            rights.grant_user_permission(fresh(self.admin), fresh(self.tech), perms.TICKET_DELETE)
        # manage_user_permissions détenue seulement temporairement : rien ne peut être accordé.
        delegate = CustomUser.objects.create_user(username='t_delegate', password='pass', role='technician')
        delegate.user_permissions.add(permission(perms.CLIENT_VIEW))
        TemporaryGrant.objects.create(user=delegate, permission=permission(perms.MANAGE_USER_PERMISSIONS),
                                      starts_at=self.now - SECOND, ends_at=self.now + timedelta(hours=2),
                                      reason='Test', granted_by=self.root)
        with self.assertRaises(RightsError):
            self.grant(actor=fresh(delegate), permission=perms.CLIENT_VIEW)
        self.assertFalse(TemporaryGrant.objects.filter(user=self.tech).exists())

    # 11 — Q5 étendue : jamais la gestion des droits, même pour un superutilisateur
    def test_rights_management_is_never_granted_temporarily(self):
        holder = Group.objects.create(name='Gère les groupes')
        holder.permissions.add(permission(perms.MANAGE_GROUPS))
        refused = {
            'manage_user_permissions': {'permission': perms.MANAGE_USER_PERMISSIONS},
            'manage_groups': {'permission': perms.MANAGE_GROUPS},
            'groupe Administrateur': {'group': Group.objects.get(name=perms.GROUP_ADMINISTRATOR)},
            'groupe contenant manage_groups': {'group': holder},
        }
        for name, what in refused.items():
            with self.subTest(case=name):
                with self.assertRaises(RightsError):
                    self.grant(actor=fresh(self.root), **what)
        self.assertFalse(TemporaryGrant.objects.exists())

    def test_backend_never_grants_rights_management(self):
        self.grant(actor=fresh(self.root), group=self.crew)
        self.crew.permissions.add(permission(perms.MANAGE_USER_PERMISSIONS), permission(perms.MANAGE_GROUPS))
        middle = self.start + timedelta(hours=1)
        self.assertTrue(self.has(perms.CLIENT_VIEW, middle))
        self.assertFalse(self.has(perms.MANAGE_USER_PERMISSIONS, middle))
        self.assertFalse(self.has(perms.MANAGE_GROUPS, middle))
        TemporaryGrant.objects.create(user=self.tech, permission=permission(perms.MANAGE_GROUPS),
                                      starts_at=self.start, ends_at=self.end, reason='Test', granted_by=self.root)
        self.assertFalse(self.has(perms.MANAGE_GROUPS, middle))

    # 12 — has_module_perms
    def test_module_perms(self):
        grant = self.grant(permission=perms.CLIENT_VIEW)  # application inventory
        middle = self.start + timedelta(hours=1)

        def module(app_label, moment):
            with at(moment):
                return fresh(self.tech).has_module_perms(app_label)

        self.assertFalse(module('inventory', self.start - SECOND))
        self.assertTrue(module('inventory', self.start))
        self.assertTrue(module('inventory', middle))
        self.assertFalse(module('inventory', self.end))
        self.assertFalse(module('licensing', middle))
        CustomUser.objects.filter(pk=self.tech.pk).update(is_active=False)
        self.assertFalse(module('inventory', middle))
        CustomUser.objects.filter(pk=self.tech.pk).update(is_active=True, is_deleted=True, deleted_at=self.now)
        self.assertFalse(module('inventory', middle))
        CustomUser.objects.filter(pk=self.tech.pk).update(is_deleted=False, deleted_at=None)
        self.assertTrue(module('inventory', middle))
        with at(middle):
            rights.revoke_temporary(fresh(self.admin), grant)
        self.assertFalse(module('inventory', middle))

    # 13 — admin Django en lecture seule, même pour un superutilisateur
    def test_admin_is_read_only(self):
        grant = self.grant(permission=perms.CLIENT_VIEW)
        self.client.force_login(self.root)
        base = '/admin/accounts/temporarygrant/'
        self.assertEqual(self.client.get(base).status_code, 200)
        self.assertEqual(self.client.get(f'{base}add/').status_code, 403)
        self.assertEqual(self.client.post(f'{base}add/', {'user': self.tech.pk, 'reason': 'x'}).status_code, 403)
        self.assertEqual(self.client.post(f'{base}{grant.pk}/change/', {'reason': 'Modifié'}).status_code, 403)
        self.assertEqual(self.client.get(f'{base}{grant.pk}/delete/').status_code, 403)
        self.assertEqual(self.client.post(f'{base}{grant.pk}/delete/', {'post': 'yes'}).status_code, 403)
        grant.refresh_from_db()
        self.assertEqual(grant.reason, 'Remplacement pendant un congé')
        self.assertEqual(TemporaryGrant.objects.count(), 1)

    # 14 — l'attribution survit à la perte des droits de celui qui l'a accordée
    def test_grant_survives_the_grantor(self):
        grant = self.grant(actor=fresh(self.admin), group=self.crew, start=self.now - SECOND,
                           end=self.now + timedelta(hours=2))
        self.admin.groups.clear()
        CustomUser.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertFalse(fresh(self.admin).has_perm(perms.MANAGE_USER_PERMISSIONS))
        self.assertTrue(fresh(self.tech).has_perm(perms.CLIENT_VIEW))
        rights.revoke_temporary(fresh(self.root), grant)
        self.assertFalse(fresh(self.tech).has_perm(perms.CLIENT_VIEW))
        change = PermissionChange.objects.get(kind=PermissionChange.TEMPORARY_GRANT, action=PermissionChange.REMOVED)
        self.assertEqual(change.actor, self.root)
