"""
Fichier : tests_history.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Historique des changements de droits (D6) et auteur du changement (P4) : middleware à
              contextvar, « système » hors requête, groupes et permissions d'un utilisateur, permissions
              d'un groupe, drapeaux is_superuser / is_staff / is_active. Ni la synchronisation P1 ni la
              migration des groupes par défaut n'écrivent d'historique.
"""

from importlib import import_module

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings

from accounts import permissions as perms
from accounts.audit import SYSTEM_LABEL, acting_as, current_actor
from accounts.middleware import CurrentActorMiddleware
from accounts.models import CustomUser, PermissionChange

C = PermissionChange


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def rows(**filters):
    """Lignes d'historique, sous une forme comparable : (type, action, concerné, élément, ancien, nouveau)."""
    return sorted((r.kind, r.action, r.target_label, r.value, r.old_value, r.new_value)
                  for r in C.objects.filter(**filters))


class ActorMiddlewareTestCase(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='mw_user', password='x')

    def call(self, user, view):
        request = RequestFactory().get('/')
        request.user = user
        return CurrentActorMiddleware(view)(request)

    def test_actor_is_the_request_user_then_reset(self):
        seen = []
        self.call(self.user, lambda request: seen.append(current_actor()) or HttpResponse())
        self.assertEqual(seen, [self.user])
        self.assertIsNone(current_actor())

    def test_actor_is_reset_when_the_view_raises(self):
        def view(request):
            self.assertEqual(current_actor(), self.user)
            raise ValueError('boom')
        with self.assertRaises(ValueError):
            self.call(self.user, view)
        self.assertIsNone(current_actor())

    def test_anonymous_request_has_no_actor(self):
        seen = []
        self.call(AnonymousUser(), lambda request: seen.append(current_actor()) or HttpResponse())
        self.assertEqual(seen, [None])

    def test_middleware_runs_after_authentication(self):
        middleware = list(settings.MIDDLEWARE)
        self.assertGreater(middleware.index('accounts.middleware.CurrentActorMiddleware'),
                           middleware.index('django.contrib.auth.middleware.AuthenticationMiddleware'))

    def test_change_made_during_a_request_is_attributed_to_its_user(self):
        group = Group.objects.create(name='Équipe nuit')
        target = CustomUser.objects.create_user(username='mw_target', password='x')
        self.call(self.user, lambda request: target.groups.add(group) or HttpResponse())
        change = C.objects.get(user=target, kind=C.USER_GROUP, value='Équipe nuit')
        self.assertEqual((change.actor, change.actor_label), (self.user, 'mw_user'))


class PermissionHistoryTestCase(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='hist_user', password='x', role='technician')
        self.group = Group.objects.create(name='Chef de chantier')
        self.view_client = permission(perms.CLIENT_VIEW)

    def test_outside_a_request_the_author_is_system(self):
        self.user.groups.add(self.group)
        change = C.objects.get(user=self.user, kind=C.USER_GROUP)
        self.assertIsNone(change.actor)
        self.assertEqual(change.actor_label, SYSTEM_LABEL)

    def test_acting_as_sets_the_author(self):
        author = CustomUser.objects.create_user(username='hist_author', password='x')
        with acting_as(author):
            self.user.groups.add(self.group)
        self.assertIsNone(current_actor())
        change = C.objects.get(user=self.user, kind=C.USER_GROUP)
        self.assertEqual((change.actor, change.actor_label), (author, 'hist_author'))

    def test_user_groups_add_remove_clear(self):
        self.user.groups.add(self.group)
        self.user.groups.remove(self.group)
        self.user.groups.remove(self.group)  # déjà retiré : aucune ligne
        self.user.groups.add(self.group)
        self.user.groups.clear()
        self.assertEqual(rows(user=self.user, kind=C.USER_GROUP), sorted([
            (C.USER_GROUP, C.ADDED, 'hist_user', 'Chef de chantier', None, None),
            (C.USER_GROUP, C.REMOVED, 'hist_user', 'Chef de chantier', None, None),
            (C.USER_GROUP, C.ADDED, 'hist_user', 'Chef de chantier', None, None),
            (C.USER_GROUP, C.REMOVED, 'hist_user', 'Chef de chantier', None, None),
            (C.USER_GROUP, C.REMOVED, 'hist_user', perms.GROUP_TECHNICIAN, None, None),
        ]))

    def test_user_groups_from_the_group_side(self):
        self.group.user_set.add(self.user)
        self.group.user_set.remove(self.user)
        self.assertEqual(rows(user=self.user, kind=C.USER_GROUP), sorted([
            (C.USER_GROUP, C.ADDED, 'hist_user', 'Chef de chantier', None, None),
            (C.USER_GROUP, C.REMOVED, 'hist_user', 'Chef de chantier', None, None),
        ]))

    def test_user_permissions(self):
        self.user.user_permissions.add(self.view_client)
        self.user.user_permissions.remove(self.view_client)
        self.view_client.user_set.add(self.user)
        self.user.user_permissions.clear()
        expected_add = (C.USER_PERMISSION, C.ADDED, 'hist_user', perms.CLIENT_VIEW, None, None)
        expected_remove = (C.USER_PERMISSION, C.REMOVED, 'hist_user', perms.CLIENT_VIEW, None, None)
        self.assertEqual(rows(user=self.user, kind=C.USER_PERMISSION),
                         sorted([expected_add, expected_remove, expected_add, expected_remove]))

    def test_group_permissions(self):
        self.group.permissions.add(self.view_client)
        self.group.permissions.remove(self.view_client)
        self.view_client.group_set.add(self.group)
        self.group.permissions.clear()
        expected_add = (C.GROUP_PERMISSION, C.ADDED, 'Chef de chantier', perms.CLIENT_VIEW, None, None)
        expected_remove = (C.GROUP_PERMISSION, C.REMOVED, 'Chef de chantier', perms.CLIENT_VIEW, None, None)
        self.assertEqual(rows(group=self.group, kind=C.GROUP_PERMISSION),
                         sorted([expected_add, expected_remove, expected_add, expected_remove]))

    def test_flags(self):
        self.user.is_staff = True
        self.user.save()
        self.user.is_active = False
        self.user.save()
        self.user.first_name = 'Sans effet'
        self.user.save()
        reloaded = CustomUser.objects.get(pk=self.user.pk)
        reloaded.is_superuser = True
        reloaded.save()
        self.assertEqual(rows(user=self.user, kind=C.USER_FLAG), sorted([
            (C.USER_FLAG, C.CHANGED, 'hist_user', 'is_staff', False, True),
            (C.USER_FLAG, C.CHANGED, 'hist_user', 'is_active', True, False),
            (C.USER_FLAG, C.CHANGED, 'hist_user', 'is_superuser', False, True),
        ]))

    def test_superuser_creation_is_recorded(self):
        root = CustomUser.objects.create_superuser(username='hist_root', email='r@example.com', password='x')
        self.assertEqual(rows(user=root, kind=C.USER_FLAG), sorted([
            (C.USER_FLAG, C.CHANGED, 'hist_root', 'is_staff', False, True),
            (C.USER_FLAG, C.CHANGED, 'hist_root', 'is_superuser', False, True),
        ]))

    def test_default_role_at_creation_writes_no_history(self):
        user = CustomUser.objects.create_user(username='hist_p1', password='x', role='manager')
        self.assertEqual(set(user.groups.values_list('name', flat=True)), {perms.GROUP_MANAGER})
        self.assertFalse(C.objects.filter(user=user).exists())

    def test_default_groups_migration_writes_no_history(self):
        """Une migration de données (modèles historiques) qui change des groupes ne laisse pas de trace."""
        loader = MigrationLoader(connection)
        state_apps = loader.project_state(loader.graph.leaf_nodes()).apps
        administrators = Group.objects.get(name=perms.GROUP_ADMINISTRATOR)
        administrators.permissions.remove(permission(perms.GROUP_VIEW))
        C.objects.all().delete()
        migration = import_module('accounts.migrations.0013_administrateur_lecture_droits')
        migration.give_rights_reading_to_administrator(state_apps, None)
        self.assertIn(permission(perms.GROUP_VIEW), administrators.permissions.all())
        self.assertFalse(C.objects.exists())

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_history_is_read_only_in_the_admin(self):
        root = CustomUser.objects.create_superuser(username='hist_admin', email='a@example.com', password='x')
        self.client.force_login(root)
        change = C.objects.filter(user=root).first()
        self.assertEqual(self.client.get('/admin/accounts/permissionchange/').status_code, 200)
        self.assertEqual(self.client.get('/admin/accounts/permissionchange/add/').status_code, 403)
        self.assertEqual(self.client.post(f'/admin/accounts/permissionchange/{change.pk}/delete/',
                                          {'post': 'yes'}).status_code, 403)
        self.assertTrue(C.objects.filter(pk=change.pk).exists())
