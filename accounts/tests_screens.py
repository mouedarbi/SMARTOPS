"""
Fichier : tests_screens.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Phase 10 du chantier « Permissions » : écrans des utilisateurs et des rôles (plan § 4.9).
              Accès § 6.1 de chaque nouvelle vue ; liste (groupes, statuts, filtres, boutons selon les droits) ;
              fiche (droits effectifs et leur origine, droits temporaires, historique) ; formulaire (groupes,
              permissions individuelles, statuts réservés) ; rôles (grille, rôles par défaut, suppression) ;
              règles anti-escalade appliquées par l'interface ; menu.
"""

from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser, PermissionChange, TemporaryGrant
from accounts.rights_display import effective_rights

LOGIN = '/auth/login/'
FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
ALL_USER_PERMS = (perms.USER_VIEW, perms.USER_ADD, perms.USER_CHANGE, perms.USER_DELETE, perms.MANAGE_USER_PERMISSIONS,
                  perms.MANAGE_GROUPS, perms.GROUP_VIEW, perms.PERMISSION_CHANGE_VIEW, perms.TEMPORARY_GRANT_VIEW)


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def bare_user(username, *labels, role='technician', **extra):
    """Compte sans groupe, avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=username, password='pass', role=role, **extra)
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in labels])
    return CustomUser.objects.get(pk=user.pk)


def fresh(user):
    return CustomUser.objects.get(pk=user.pk)


def account_data(user, **changes):
    """Données du formulaire telles qu'un navigateur les envoie (groupes et permissions actuels compris)."""
    data = {'username': user.username, 'first_name': user.first_name, 'last_name': user.last_name,
            'email': user.email or f'{user.username}@example.com', 'language': user.language,
            'groups': [str(pk) for pk in user.groups.values_list('pk', flat=True)],
            'user_permissions': [str(pk) for pk in user.user_permissions.values_list('pk', flat=True)]}
    for flag in ('is_active', 'is_field_worker', 'is_superuser', 'is_staff'):
        if getattr(user, flag):
            data[flag] = 'on'
    for name, value in changes.items():
        if value is None:
            data.pop(name, None)
        else:
            data[name] = value
    return data


@override_settings(**FAST)
class ScreensAccessTestCase(TestCase):
    """§ 6.1 pour chaque nouvelle vue."""

    # nom → (méthode, permissions exigées, statut en cas d'accès)
    VIEWS = {
        'user_detail': ('get', (perms.USER_VIEW,), 200),
        'temporary_grant_create': ('post', (perms.USER_VIEW, perms.TEMPORARY_GRANT_VIEW,
                                            perms.MANAGE_USER_PERMISSIONS), 200),
        'temporary_grant_revoke': ('post', (perms.USER_VIEW, perms.TEMPORARY_GRANT_VIEW,
                                            perms.MANAGE_USER_PERMISSIONS), 302),
        'group_list': ('get', (perms.GROUP_VIEW,), 200),
        'group_create': ('get', (perms.GROUP_VIEW, perms.MANAGE_GROUPS), 200),
        'group_edit': ('get', (perms.GROUP_VIEW, perms.MANAGE_GROUPS), 200),
        'group_delete': ('post', (perms.GROUP_VIEW, perms.MANAGE_GROUPS), 302),
    }

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='a_root', email='root@example.com', password='pass')
        self.target = CustomUser.objects.create_user(username='a_target', password='pass', role='technician')
        self.grant = TemporaryGrant.objects.create(
            user=self.target, permission=permission(perms.CLIENT_VIEW), starts_at=timezone.now(),
            ends_at=timezone.now() + timedelta(days=1), reason='Test', granted_by=self.root)
        self.group = Group.objects.create(name='Rôle libre')

    def url(self, name):
        if name in ('user_detail', 'temporary_grant_create'):
            return reverse(name, args=[self.target.pk])
        if name == 'temporary_grant_revoke':
            return reverse(name, args=[self.target.pk, self.grant.pk])
        if name in ('group_edit', 'group_delete'):
            return reverse(name, args=[self.group.pk])
        return reverse(name)

    def call(self, name, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        method = self.VIEWS[name][0]
        url = self.url(name)
        return url, getattr(self.client, method)(url)

    def assertAllowed(self, name, user):
        url, response = self.call(name, user)
        self.assertEqual(response.status_code, self.VIEWS[name][2], url)

    def test_anonymous_is_sent_to_login(self):
        for name in self.VIEWS:
            with self.subTest(view=name):
                url, response = self.call(name)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, f'{LOGIN}?next={url}')

    def test_each_missing_permission_gives_403(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            for missing in required:
                with self.subTest(view=name, missing=missing):
                    user = bare_user(f'a_no_{name}_{missing.rsplit(".", 1)[1]}',
                                     *[p for p in ALL_USER_PERMS if p != missing])
                    self.assertEqual(self.call(name, user)[1].status_code, 403)

    def test_individual_permissions(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name):
                self.assertAllowed(name, bare_user(f'a_ind_{name}', *required))

    def test_permissions_through_a_group(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name):
                group = Group.objects.create(name=f'Accès {name}')
                group.permissions.add(*[permission(p) for p in required])
                user = bare_user(f'a_grp_{name}')
                user.groups.add(group)
                self.assertAllowed(name, fresh(user))

    def test_superuser(self):
        for name in self.VIEWS:
            with self.subTest(view=name):
                if name == 'group_delete':
                    self.group = Group.objects.create(name='Rôle à supprimer')
                if name == 'temporary_grant_revoke':
                    self.grant.revoked_at = None
                    self.grant.save()
                self.assertAllowed(name, self.root)

    def test_inactive_or_deleted_account_is_refused(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name, account='inactif'):
                user = bare_user(f'a_off_{name}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                _url, response = self.call(name, fresh(user))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(view=name, account='supprimé'):
                user = bare_user(f'a_del_{name}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at=timezone.now())
                self.assertEqual(self.call(name, fresh(user))[1].status_code, 403)

    def test_default_groups(self):
        admin = CustomUser.objects.create_user(username='a_admin', password='pass', role='admin')
        manager = CustomUser.objects.create_user(username='a_manager', password='pass', role='manager')
        tech = CustomUser.objects.create_user(username='a_tech', password='pass', role='technician')
        for name in self.VIEWS:
            with self.subTest(view=name, group='Administrateur'):
                if name == 'group_delete':
                    self.group = Group.objects.create(name=f'Rôle {name}')
                self.assertAllowed(name, admin)
            for user in (manager, tech):
                with self.subTest(view=name, group=user.role):
                    self.assertEqual(self.call(name, user)[1].status_code, 403)

    def test_post_only_views(self):
        self.client.force_login(self.root)
        for name in ('temporary_grant_create', 'temporary_grant_revoke', 'group_delete'):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(self.url(name)).status_code, 405)

    def test_required_permissions_are_declared(self):
        from accounts import views
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name):
                self.assertEqual(sorted(getattr(views, name).required_permissions), sorted(required))

    def test_deleted_user_has_no_detail(self):
        CustomUser.objects.filter(pk=self.target.pk).update(is_deleted=True, deleted_at=timezone.now())
        self.client.force_login(self.root)
        self.assertEqual(self.client.get(reverse('user_detail', args=[self.target.pk])).status_code, 404)


@override_settings(**FAST)
class UserListScreenTestCase(TestCase):

    def setUp(self):
        self.viewer = bare_user('l_viewer', perms.USER_VIEW, role='manager')
        self.tech = CustomUser.objects.create_user(username='l_tech', password='pass', role='technician')
        self.manager = CustomUser.objects.create_user(username='l_manager', password='pass', role='manager')
        self.off = CustomUser.objects.create_user(username='l_off', password='pass', role='manager', is_active=False)
        self.root = CustomUser.objects.create_superuser(username='l_root', email='r@example.com', password='pass')

    def page(self, user=None, **params):
        self.client.force_login(user or self.viewer)
        return self.client.get(reverse('user_list'), params)

    def names(self, response):
        return [u.username for u in response.context['users']]

    def test_groups_statuses_and_link_to_detail(self):
        html = self.page().content.decode()
        self.assertIn(reverse('user_detail', args=[self.tech.pk]), html)
        row = html.split('data-user="l_tech"')[1].split('</tr>')[0]
        self.assertIn('Technicien', row)
        self.assertIn('data-status="field-worker"', row)
        self.assertNotIn('data-status="superuser"', row)
        root_row = html.split('data-user="l_root"')[1].split('</tr>')[0]
        self.assertIn('data-status="superuser"', root_row)
        self.assertIn('Suspendu', html.split('data-user="l_off"')[1].split('</tr>')[0])

    def test_filters(self):
        manager_group = Group.objects.get(name=perms.GROUP_MANAGER)
        self.assertEqual(self.names(self.page(group=manager_group.pk)), ['l_manager', 'l_off'])
        self.assertEqual(self.names(self.page(status='inactive')), ['l_off'])
        self.assertEqual(self.names(self.page(status='superuser')), ['l_root'])
        self.assertEqual(self.names(self.page(status='field_worker')), ['l_tech'])
        self.assertNotIn('l_off', self.names(self.page(status='active')))
        self.assertEqual(self.names(self.page(group=manager_group.pk, status='active')), ['l_manager'])
        # Filtre inconnu : ignoré.
        self.assertEqual(len(self.names(self.page(status='nimporte', group='x'))), 5)

    def test_buttons_follow_permissions(self):
        html = self.page().content.decode()
        for action in ('user-create', 'user-edit', 'user-delete'):
            with self.subTest(action=action, droit='absent'):
                self.assertNotIn(f'data-action="{action}"', html)
        full = bare_user('l_full', perms.USER_VIEW, perms.USER_ADD, perms.USER_CHANGE, perms.USER_DELETE,
                         role='manager')
        html = self.page(full).content.decode()
        for action in ('user-create', 'user-edit', 'user-delete'):
            with self.subTest(action=action, droit='présent'):
                self.assertIn(f'data-action="{action}"', html)


@override_settings(**FAST)
class UserDetailScreenTestCase(TestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(username='d_admin', password='pass', role='admin')
        self.root = CustomUser.objects.create_superuser(username='d_root', email='r@example.com', password='pass')
        self.target = bare_user('d_target', perms.CLIENT_VIEW)
        self.group = Group.objects.create(name='Lecteurs')
        self.group.permissions.add(permission(perms.CLIENT_VIEW), permission(perms.BUILDING_VIEW))
        self.target.groups.add(self.group)

    def page(self, user, target=None):
        self.client.force_login(user)
        return self.client.get(reverse('user_detail', args=[(target or self.target).pk]))

    def rows(self, response):
        return {row['code']: row['sources'] for module in response.context['modules'] for row in module['permissions']}

    def test_effective_rights_and_their_origin(self):
        now = timezone.now()
        temp_group = Group.objects.create(name='Renfort')
        temp_group.permissions.add(permission(perms.TICKET_VIEW))
        TemporaryGrant.objects.create(user=self.target, group=temp_group, starts_at=now - timedelta(hours=1),
                                      ends_at=now + timedelta(days=2), reason='Renfort', granted_by=self.root)
        TemporaryGrant.objects.create(user=self.target, permission=permission(perms.EQUIPMENT_VIEW),
                                      starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=2),
                                      reason='À venir', granted_by=self.root)
        TemporaryGrant.objects.create(user=self.target, permission=permission(perms.TICKET_ADD),
                                      starts_at=now - timedelta(hours=1), ends_at=now + timedelta(days=2),
                                      reason='Révoqué', granted_by=self.root, revoked_at=now, revoked_by=self.root)
        response = self.page(self.admin)
        rows = self.rows(response)
        self.assertEqual(set(rows), fresh(self.target).get_all_permissions())
        self.assertEqual([(s['kind'], s['name']) for s in rows[perms.CLIENT_VIEW]],
                         [('individual', None), ('group', 'Lecteurs')])
        self.assertEqual([(s['kind'], s['name']) for s in rows[perms.BUILDING_VIEW]], [('group', 'Lecteurs')])
        self.assertEqual([(s['kind'], s['name']) for s in rows[perms.TICKET_VIEW]], [('temporary', 'Renfort')])
        self.assertNotIn(perms.EQUIPMENT_VIEW, rows)
        self.assertNotIn(perms.TICKET_ADD, rows)
        html = response.content.decode()
        self.assertIn('via le groupe Renfort — temporaire, jusqu', html)
        self.assertIn('data-module="inventory"', html)
        self.assertIn('Inventaire', html)
        self.assertIn('Consulter : ', html)

    def test_temporary_rights_never_show_rights_management(self):
        group = Group.objects.create(name='Avec gestion')
        group.permissions.add(permission(perms.CLIENT_VIEW))
        TemporaryGrant.objects.create(user=self.target, group=group, starts_at=timezone.now(),
                                      ends_at=timezone.now() + timedelta(days=1), reason='x', granted_by=self.root)
        group.permissions.add(permission(perms.MANAGE_USER_PERMISSIONS))
        codes = {row['code'] for module in effective_rights(fresh(self.target)) for row in module['permissions']}
        self.assertNotIn(perms.MANAGE_USER_PERMISSIONS, codes)
        self.assertEqual(codes, fresh(self.target).get_all_permissions())

    def test_superuser_and_inactive_accounts(self):
        self.assertContains(self.page(self.admin, self.root), 'data-rights="all"')
        CustomUser.objects.filter(pk=self.target.pk).update(is_active=False)
        response = self.page(self.admin)
        self.assertContains(response, 'data-rights="none"')
        self.assertEqual(response.context['modules'], [])

    def test_sections_follow_permissions(self):
        viewer = bare_user('d_viewer', perms.USER_VIEW)
        html = self.page(viewer).content.decode()
        for marker in ('id="temporary-grants"', 'id="rights-history"', 'data-action="user-edit"',
                       'id="temporary-grant-form"'):
            with self.subTest(marker=marker, droit='absent'):
                self.assertNotIn(marker, html)
        self.assertIn('id="effective-rights"', html)
        html = self.page(self.admin).content.decode()
        for marker in ('id="temporary-grants"', 'id="rights-history"', 'data-action="user-edit"',
                       'id="temporary-grant-form"'):
            with self.subTest(marker=marker, droit='présent'):
                self.assertIn(marker, html)

    def test_temporary_section_without_management(self):
        reader = bare_user('d_reader', perms.USER_VIEW, perms.TEMPORARY_GRANT_VIEW)
        TemporaryGrant.objects.create(user=self.target, permission=permission(perms.TICKET_VIEW),
                                      starts_at=timezone.now(), ends_at=timezone.now() + timedelta(days=1),
                                      reason='Lecture', granted_by=self.root)
        html = self.page(reader).content.decode()
        self.assertIn('id="temporary-grants"', html)
        self.assertIn('Lecture', html)
        self.assertNotIn('data-action="grant-revoke"', html)
        self.assertNotIn('id="temporary-grant-form"', html)

    def test_no_grant_form_on_ones_own_detail(self):
        html = self.page(self.admin, self.admin).content.decode()
        self.assertIn('id="temporary-grants"', html)
        self.assertNotIn('id="temporary-grant-form"', html)

    def test_history_lists_changes_of_this_user(self):
        rights.grant_user_permission(self.admin, self.target, perms.BUILDING_VIEW)
        other = bare_user('d_other')
        rights.grant_user_permission(self.admin, other, perms.EQUIPMENT_VIEW)
        response = self.page(self.admin)
        values = [change.value for change in response.context['history']]
        self.assertIn(perms.BUILDING_VIEW, values)
        self.assertNotIn(perms.EQUIPMENT_VIEW, values)
        self.assertContains(response, 'd_admin')

    def test_history_is_paginated(self):
        for _ in range(30):
            rights.grant_user_permission(self.admin, self.target, perms.BUILDING_VIEW)
            rights.revoke_user_permission(self.admin, self.target, perms.BUILDING_VIEW)
        total = PermissionChange.objects.filter(user=self.target).count()
        self.assertGreater(total, 60)
        response = self.page(self.admin)
        self.assertEqual(len(response.context['history']), 50)
        self.assertEqual(response.context['history'][0], PermissionChange.objects.filter(user=self.target).first())
        self.client.force_login(self.admin)
        second = self.client.get(reverse('user_detail', args=[self.target.pk]), {'page': 2})
        self.assertEqual(len(second.context['history']), total - 50)


@override_settings(**FAST)
class UserFormScreenTestCase(TestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(username='f_admin', password='pass', role='admin',
                                                    email='admin@example.com')
        self.root = CustomUser.objects.create_superuser(username='f_root', email='r@example.com', password='pass')
        self.target = CustomUser.objects.create_user(username='f_target', password='pass', role='manager',
                                                     email='t@example.com')
        self.extra = Group.objects.create(name='Lecteurs')
        self.extra.permissions.add(permission(perms.CLIENT_VIEW))

    def edit(self, actor, user, **changes):
        self.client.force_login(actor)
        return self.client.post(reverse('user_edit', args=[user.pk]), account_data(user, **changes))

    def assertRefused(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())

    def assertLocked(self, actor, user, reason):
        """Droits en lecture seule : raison affichée, champs désactivés (une valeur envoyée est ignorée)."""
        self.client.force_login(actor)
        response = self.client.get(reverse('user_edit', args=[user.pk]))
        self.assertContains(response, 'id="rights-locked"')
        self.assertContains(response, reason)
        form = response.context['form']
        for name in ('groups', 'user_permissions', 'is_active'):
            self.assertTrue(form.fields[name].disabled, name)

    def test_fields_follow_permissions(self):
        editor = bare_user('f_editor', perms.USER_VIEW, perms.USER_CHANGE)
        self.client.force_login(editor)
        html = self.client.get(reverse('user_edit', args=[self.target.pk])).content.decode()
        for name in ('groups', 'user_permissions', 'is_superuser', 'is_staff'):
            with self.subTest(field=name, droit='absent'):
                self.assertNotIn(f'name="{name}"', html)
        self.assertIn('name="is_field_worker"', html)
        self.client.force_login(self.admin)
        html = self.client.get(reverse('user_edit', args=[self.target.pk])).content.decode()
        self.assertIn('name="groups"', html)
        self.assertIn('name="user_permissions"', html)
        self.assertNotIn('name="is_superuser"', html)
        self.client.force_login(self.root)
        html = self.client.get(reverse('user_edit', args=[self.target.pk])).content.decode()
        self.assertIn('name="is_superuser"', html)
        self.assertIn('name="is_staff"', html)

    def test_groups_are_checked_and_inherited_rights_are_marked(self):
        self.target.groups.add(self.extra)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('user_edit', args=[self.target.pk]))
        choices = {c['group'].name: c['checked'] for c in response.context['form'].group_choices()}
        self.assertEqual(choices, {perms.GROUP_ADMINISTRATOR: False, perms.GROUP_MANAGER: True,
                                   perms.GROUP_TECHNICIAN: False, 'Lecteurs': True})
        html = response.content.decode()
        self.assertIn(f'data-inherited="{perms.CLIENT_VIEW}"', html)
        self.assertNotIn('name="role"', html)
        self.assertNotIn(' disabled', html.split('id="user-groups-field"')[1].split('</fieldset>')[0])

    def test_groups_and_permissions_are_saved_with_history(self):
        managers = str(Group.objects.get(name=perms.GROUP_MANAGER).pk)
        response = self.edit(self.admin, self.target, groups=[managers, str(self.extra.pk)],
                             user_permissions=[str(permission(perms.TICKET_ASSIGN).pk)])
        self.assertRedirects(response, reverse('user_detail', args=[self.target.pk]), fetch_redirect_response=False)
        target = fresh(self.target)
        self.assertEqual(set(target.groups.values_list('name', flat=True)), {perms.GROUP_MANAGER, 'Lecteurs'})
        self.assertEqual([p.codename for p in target.user_permissions.all()], ['assign_ticket'])
        added = PermissionChange.objects.filter(user=target, action=PermissionChange.ADDED)
        self.assertEqual({(c.value, c.actor) for c in added},
                         {('Lecteurs', self.admin), (perms.TICKET_ASSIGN, self.admin)})
        # Retrait : tracé aussi.
        self.edit(self.admin, fresh(self.target), groups=[managers], user_permissions=[])
        target = fresh(self.target)
        self.assertEqual(list(target.groups.values_list('name', flat=True)), [perms.GROUP_MANAGER])
        self.assertFalse(target.user_permissions.exists())
        self.assertTrue(PermissionChange.objects.filter(user=target, action=PermissionChange.REMOVED,
                                                        value='Lecteurs').exists())

    def test_only_owned_rights_are_granted_and_nothing_is_saved(self):
        not_owned = permission(perms.TICKET_DELETE)  # dans aucun groupe : superutilisateur seul
        response = self.edit(self.admin, self.target, first_name='Changé', user_permissions=[str(not_owned.pk)])
        self.assertRefused(response)
        target = fresh(self.target)
        self.assertFalse(target.user_permissions.exists())
        self.assertEqual(target.first_name, '')
        owner_only = Group.objects.create(name='Suppression')
        owner_only.permissions.add(not_owned)
        self.assertRefused(self.edit(self.admin, self.target, groups=[str(owner_only.pk)]))
        self.assertFalse(fresh(self.target).groups.filter(pk=owner_only.pk).exists())
        # Droit réservé au superutilisateur : lui-même ne peut pas l'accorder.
        self.assertRefused(self.edit(self.root, self.target, user_permissions=[str(not_owned.pk)]))
        self.assertFalse(fresh(self.target).user_permissions.exists())

    def test_nobody_changes_their_own_groups_or_permissions(self):
        # Ses propres droits sont en lecture seule : les valeurs envoyées quand même sont ignorées.
        self.assertLocked(self.admin, self.admin, 'Personne ne peut modifier ses propres droits.')
        self.edit(self.admin, self.admin, groups=[str(self.extra.pk)])
        self.edit(self.admin, self.admin, user_permissions=[str(permission(perms.CLIENT_VIEW).pk)])
        admin = fresh(self.admin)
        self.assertFalse(admin.groups.filter(pk=self.extra.pk).exists())
        self.assertFalse(admin.user_permissions.exists())
        # Les retraits aussi.
        admin.groups.add(self.extra)
        admin.user_permissions.add(permission(perms.CLIENT_VIEW))
        self.client.post(reverse('user_edit', args=[admin.pk]), account_data(fresh(admin), groups=[]))
        self.client.post(reverse('user_edit', args=[admin.pk]), account_data(fresh(admin), user_permissions=[]))
        admin = fresh(self.admin)
        self.assertTrue(admin.groups.filter(pk=self.extra.pk).exists())
        self.assertTrue(admin.user_permissions.exists())

    def test_rights_fields_are_ignored_without_rights_management(self):
        editor = bare_user('f_editor2', perms.USER_VIEW, perms.USER_CHANGE)
        response = self.edit(editor, self.target, first_name='Nom', groups=[str(self.extra.pk)],
                             user_permissions=[str(permission(perms.CLIENT_VIEW).pk)], is_superuser='on',
                             is_staff='on')
        self.assertEqual(response.status_code, 302)
        target = fresh(self.target)
        self.assertEqual(target.first_name, 'Nom')
        self.assertFalse(target.groups.filter(pk=self.extra.pk).exists())
        self.assertFalse(target.user_permissions.exists())
        self.assertFalse(target.is_superuser or target.is_staff)

    def test_superuser_status_only_by_a_superuser(self):
        self.edit(self.admin, self.target, is_superuser='on', is_staff='on')
        self.assertFalse(fresh(self.target).is_superuser)
        self.assertEqual(self.edit(self.root, self.target, is_superuser='on', is_staff='on').status_code, 302)
        target = fresh(self.target)
        self.assertTrue(target.is_superuser and target.is_staff)
        self.assertTrue(PermissionChange.objects.filter(user=target, value='is_superuser', actor=self.root,
                                                        new_value=True).exists())
        self.assertEqual(self.edit(self.root, target, is_superuser=None, is_staff=None).status_code, 302)
        target = fresh(self.target)
        self.assertFalse(target.is_superuser or target.is_staff)

    def test_last_superuser_cannot_be_deactivated_from_the_form(self):
        # Les droits d'un superutilisateur sont en lecture seule pour qui n'est pas superutilisateur.
        self.assertLocked(self.admin, self.root, "Seul un superutilisateur peut modifier les droits")
        self.edit(self.admin, self.root, is_active=None)
        self.assertTrue(fresh(self.root).is_active)

    def test_field_worker_status_follows_the_box(self):
        editor = bare_user('f_editor3', perms.USER_VIEW, perms.USER_CHANGE)
        self.assertEqual(self.edit(editor, self.target, is_field_worker='on').status_code, 302)
        self.assertTrue(fresh(self.target).is_field_worker)
        self.assertEqual(self.edit(editor, fresh(self.target), is_field_worker=None).status_code, 302)
        self.assertFalse(fresh(self.target).is_field_worker)

    def test_create_with_groups_and_permissions(self):
        self.client.force_login(self.admin)
        technicians = str(Group.objects.get(name=perms.GROUP_TECHNICIAN).pk)
        data = {'username': 'f_new', 'email': 'new@example.com', 'language': 'fr', 'is_active': 'on',
                'password': 'Une-phrase-de-passe-42',
                'password_confirm': 'Une-phrase-de-passe-42', 'groups': [technicians, str(self.extra.pk)],
                'user_permissions': [str(permission(perms.BUILDING_VIEW).pk)]}
        response = self.client.post(reverse('user_create'), data)
        new = CustomUser.objects.get(username='f_new')
        self.assertRedirects(response, reverse('user_detail', args=[new.pk]), fetch_redirect_response=False)
        self.assertEqual(set(new.groups.values_list('name', flat=True)), {perms.GROUP_TECHNICIAN, 'Lecteurs'})
        self.assertEqual([p.codename for p in new.user_permissions.all()], ['view_building'])
        refused = {**data, 'username': 'f_new2', 'email': 'n2@example.com',
                   'user_permissions': [str(permission(perms.TICKET_DELETE).pk)]}
        self.assertRefused(self.client.post(reverse('user_create'), refused))
        self.assertFalse(CustomUser.objects.filter(username='f_new2').exists())


@override_settings(**FAST)
class TemporaryGrantScreenTestCase(TestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(username='t_admin', password='pass', role='admin')
        self.target = CustomUser.objects.create_user(username='t_target', password='pass', role='technician')
        self.client.force_login(self.admin)

    def grant(self, **data):
        end = (timezone.localtime() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        values = {'permission': str(permission(perms.CLIENT_VIEW).pk), 'ends_at': end, 'reason': 'Remplacement'}
        values.update(data)
        return self.client.post(reverse('temporary_grant_create', args=[self.target.pk]),
                                {k: v for k, v in values.items() if v is not None})

    def test_grant_and_revoke(self):
        response = self.grant()
        self.assertRedirects(response, reverse('user_detail', args=[self.target.pk]), fetch_redirect_response=False)
        grant = TemporaryGrant.objects.get(user=self.target)
        self.assertEqual((grant.granted_by, grant.reason), (self.admin, 'Remplacement'))
        self.assertTrue(fresh(self.target).has_perm(perms.CLIENT_VIEW))
        self.assertTrue(PermissionChange.objects.filter(user=self.target, kind=PermissionChange.TEMPORARY_GRANT,
                                                        action=PermissionChange.ADDED).exists())
        html = self.client.get(reverse('user_detail', args=[self.target.pk])).content.decode()
        self.assertIn(f'data-grant="{grant.pk}"', html)
        self.client.post(reverse('temporary_grant_revoke', args=[self.target.pk, grant.pk]))
        grant.refresh_from_db()
        self.assertEqual(grant.revoked_by, self.admin)
        self.assertFalse(fresh(self.target).has_perm(perms.CLIENT_VIEW))
        html = self.client.get(reverse('user_detail', args=[self.target.pk])).content.decode()
        self.assertIn(f'data-past-grant="{grant.pk}"', html)
        self.assertNotIn(f'data-grant="{grant.pk}"', html)

    def test_group_grant_with_a_start(self):
        group = Group.objects.create(name='Lecture clients')
        group.permissions.add(permission(perms.CLIENT_VIEW))
        start = (timezone.localtime() + timedelta(hours=2)).replace(second=0, microsecond=0)
        self.grant(permission='', group=str(group.pk), starts_at=start.strftime('%Y-%m-%dT%H:%M'))
        grant = TemporaryGrant.objects.get(user=self.target)
        self.assertEqual((grant.group, grant.starts_at), (group, start))
        self.assertFalse(fresh(self.target).has_perm(perms.CLIENT_VIEW))

    def test_invalid_entries_are_refused(self):
        group = Group.objects.create(name='Lecture')
        for data in ({'group': str(group.pk)}, {'permission': ''}, {'reason': ''},
                     {'ends_at': (timezone.localtime() - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')}):
            with self.subTest(data=data):
                response = self.grant(**data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['grant_form'].errors)
        self.assertFalse(TemporaryGrant.objects.exists())

    def test_rights_management_is_never_offered_nor_granted(self):
        self.client.force_login(CustomUser.objects.create_superuser(username='t_root', email='r@example.com',
                                                                    password='pass'))
        form = self.client.get(reverse('user_detail', args=[self.target.pk])).context['grant_form']
        offered = {f'{p.content_type.app_label}.{p.codename}' for p in form.fields['permission'].queryset}
        self.assertNotIn(perms.MANAGE_USER_PERMISSIONS, offered)
        self.assertNotIn(perms.MANAGE_GROUPS, offered)
        self.assertIn(perms.CLIENT_VIEW, offered)
        self.assertNotIn(perms.GROUP_ADMINISTRATOR, set(form.fields['group'].queryset.values_list('name', flat=True)))
        response = self.grant(permission=str(permission(perms.MANAGE_GROUPS).pk))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(TemporaryGrant.objects.exists())

    def test_only_owned_rights_and_never_oneself(self):
        response = self.grant(permission=str(permission(perms.TICKET_DELETE).pk))
        self.assertTrue(response.context['grant_form'].non_field_errors())
        response = self.client.post(reverse('temporary_grant_create', args=[self.admin.pk]), {
            'permission': str(permission(perms.CLIENT_VIEW).pk), 'reason': 'Moi',
            'ends_at': (timezone.localtime() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')})
        self.assertNotIn('grant_form', response.context)
        self.assertContains(response, 'Personne ne peut modifier ses propres droits.')
        self.assertFalse(TemporaryGrant.objects.exists())

    def test_revoking_ones_own_grant_is_refused(self):
        root = CustomUser.objects.create_superuser(username='t_root2', email='r2@example.com', password='pass')
        grant = rights.grant_temporary(root, self.admin, permission=perms.CLIENT_VIEW,
                                       ends_at=timezone.now() + timedelta(days=1), reason='x')
        response = self.client.post(reverse('temporary_grant_revoke', args=[self.admin.pk, grant.pk]), follow=True)
        self.assertContains(response, 'Personne ne peut modifier ses propres droits.')
        grant.refresh_from_db()
        self.assertIsNone(grant.revoked_at)

    def test_revoke_checks_the_user_of_the_grant(self):
        other = CustomUser.objects.create_user(username='t_other', password='pass', role='technician')
        grant = rights.grant_temporary(self.admin, other, permission=perms.CLIENT_VIEW,
                                       ends_at=timezone.now() + timedelta(days=1), reason='x')
        response = self.client.post(reverse('temporary_grant_revoke', args=[self.target.pk, grant.pk]))
        self.assertEqual(response.status_code, 404)
        grant.refresh_from_db()
        self.assertIsNone(grant.revoked_at)


@override_settings(**FAST)
class GroupScreensTestCase(TestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(username='g_admin', password='pass', role='admin')
        self.group = Group.objects.create(name='Lecteurs')
        self.group.permissions.add(permission(perms.CLIENT_VIEW))
        self.client.force_login(self.admin)

    def save(self, url, name, *labels):
        return self.client.post(url, {'name': name, 'permissions': [str(permission(label).pk) for label in labels]})

    def codes(self, group):
        return {f'{p.content_type.app_label}.{p.codename}' for p in Group.objects.get(pk=group.pk).permissions.all()}

    def test_list(self):
        CustomUser.objects.create_user(username='g_member', password='pass', role='manager').groups.add(self.group)
        CustomUser.objects.create_user(username='g_gone', password='pass', role='manager', is_deleted=True,
                                       deleted_at=timezone.now()).groups.add(self.group)
        response = self.client.get(reverse('group_list'))
        groups = {g.name: g for g in response.context['groups']}
        self.assertEqual((groups['Lecteurs'].members, groups['Lecteurs'].permission_count), (1, 1))
        html = response.content.decode()
        row = html.split('data-group="Lecteurs"')[1].split('</tr>')[0]
        self.assertIn('data-action="group-delete"', row)
        self.assertNotIn('data-default-group', row)
        default_row = html.split(f'data-group="{perms.GROUP_MANAGER}"')[1].split('</tr>')[0]
        self.assertIn('data-default-group', default_row)
        self.assertIn('data-action="group-edit"', default_row)
        self.assertNotIn('data-action="group-delete"', default_row)
        self.assertIn('data-action="group-create"', html)

    def test_list_without_management(self):
        reader = bare_user('g_reader', perms.GROUP_VIEW)
        self.client.force_login(reader)
        html = self.client.get(reverse('group_list')).content.decode()
        self.assertIn('data-group="Lecteurs"', html)
        for action in ('group-create', 'group-edit', 'group-delete'):
            with self.subTest(action=action):
                self.assertNotIn(f'data-action="{action}"', html)

    def test_create_and_edit_with_history(self):
        response = self.save(reverse('group_create'), 'Chef de chantier', perms.TICKET_VIEW, perms.TICKET_ASSIGN)
        self.assertRedirects(response, reverse('group_list'), fetch_redirect_response=False)
        chef = Group.objects.get(name='Chef de chantier')
        self.assertEqual(self.codes(chef), {perms.TICKET_VIEW, perms.TICKET_ASSIGN})
        self.save(reverse('group_edit', args=[chef.pk]), 'Chef d’équipe', perms.TICKET_VIEW)
        chef.refresh_from_db()
        self.assertEqual(chef.name, 'Chef d’équipe')
        self.assertEqual(self.codes(chef), {perms.TICKET_VIEW})
        changes = PermissionChange.objects.filter(group=chef, kind=PermissionChange.GROUP_PERMISSION)
        self.assertEqual({(c.action, c.value, c.actor) for c in changes},
                         {(PermissionChange.ADDED, perms.TICKET_VIEW, self.admin),
                          (PermissionChange.ADDED, perms.TICKET_ASSIGN, self.admin),
                          (PermissionChange.REMOVED, perms.TICKET_ASSIGN, self.admin)})

    def test_grid_is_grouped_by_module(self):
        html = self.client.get(reverse('group_edit', args=[self.group.pk])).content.decode()
        self.assertIn('data-permission-grid="permissions"', html)
        self.assertIn('data-module="maintenance"', html)
        self.assertIn(f'data-code="{perms.CLIENT_VIEW}" checked', html)
        self.assertIn(f'data-code="{perms.BUILDING_VIEW}" class', html)

    def test_only_owned_permissions_are_granted(self):
        response = self.save(reverse('group_create'), 'Supprimeurs', perms.TICKET_DELETE)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(Group.objects.filter(name='Supprimeurs').exists())
        response = self.save(reverse('group_edit', args=[self.group.pk]), 'Lecteurs', perms.TICKET_DELETE)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(self.codes(self.group), {perms.CLIENT_VIEW})

    def test_nobody_edits_a_group_they_belong_to(self):
        administrators = Group.objects.get(name=perms.GROUP_ADMINISTRATOR)
        before = self.codes(administrators)
        response = self.save(reverse('group_edit', args=[administrators.pk]), perms.GROUP_ADMINISTRATOR,
                             perms.CLIENT_VIEW)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(self.codes(administrators), before)

    def test_default_groups_keep_their_name(self):
        managers = Group.objects.get(name=perms.GROUP_MANAGER)
        labels = sorted(self.codes(managers) - {perms.SYSTEM_CONFIG_CHANGE})
        response = self.save(reverse('group_edit', args=[managers.pk]), 'Renommé', *labels)
        self.assertEqual(response.status_code, 302)
        managers.refresh_from_db()
        self.assertEqual(managers.name, perms.GROUP_MANAGER)
        self.assertNotIn(perms.SYSTEM_CONFIG_CHANGE, self.codes(managers))
        response = self.save(reverse('group_edit', args=[self.group.pk]), perms.GROUP_TECHNICIAN)
        self.assertIn('name', response.context['form'].errors)
        response = self.save(reverse('group_create'), perms.GROUP_MANAGER)
        self.assertIn('name', response.context['form'].errors)

    def test_delete(self):
        response = self.client.post(reverse('group_delete', args=[self.group.pk]))
        self.assertRedirects(response, reverse('group_list'), fetch_redirect_response=False)
        self.assertFalse(Group.objects.filter(name='Lecteurs').exists())
        self.assertTrue(PermissionChange.objects.filter(kind=PermissionChange.GROUP_PERMISSION,
                                                        action=PermissionChange.REMOVED, target_label='Lecteurs',
                                                        actor=self.admin).exists())

    def test_delete_refusals(self):
        member = CustomUser.objects.create_user(username='g_m', password='pass', role='manager')
        member.groups.add(self.group)
        response = self.client.post(reverse('group_delete', args=[self.group.pk]), follow=True)
        self.assertContains(response, 'Ce rôle est attribué à 1 utilisateur')
        member.groups.remove(self.group)
        grant = TemporaryGrant.objects.create(user=member, group=self.group, starts_at=timezone.now(),
                                              ends_at=timezone.now() + timedelta(days=1), reason='x',
                                              granted_by=self.admin)
        response = self.client.post(reverse('group_delete', args=[self.group.pk]), follow=True)
        self.assertContains(response, 'droit temporaire en cours ou à venir')
        grant.revoked_at = timezone.now()
        grant.save()
        manager_group = Group.objects.get(name=perms.GROUP_MANAGER)
        response = self.client.post(reverse('group_delete', args=[manager_group.pk]), follow=True)
        self.assertContains(response, 'Les rôles par défaut ne peuvent pas être supprimés.')
        self.assertTrue(Group.objects.filter(pk=manager_group.pk).exists())
        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())
        # Un compte supprimé logiquement ne bloque pas ; ses liens sont retirés avec trace.
        gone = CustomUser.objects.create_user(username='g_gone2', password='pass', role='manager', is_deleted=True,
                                              deleted_at=timezone.now())
        gone.groups.add(self.group)
        self.client.post(reverse('group_delete', args=[self.group.pk]))
        self.assertFalse(Group.objects.filter(pk=self.group.pk).exists())
        self.assertTrue(PermissionChange.objects.filter(user=gone, kind=PermissionChange.USER_GROUP,
                                                        action=PermissionChange.REMOVED).exists())

    def test_member_cannot_delete_their_group(self):
        self.admin.groups.add(self.group)
        response = self.client.post(reverse('group_delete', args=[self.group.pk]), follow=True)
        self.assertContains(response, 'Personne ne peut modifier un groupe dont il est membre.')
        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())


@override_settings(**FAST)
class TechnicalPermissionsTestCase(TestCase):
    """Permissions des composants internes de Django : jamais proposées ; celles déjà données sont conservées."""

    TECHNICAL = ('contenttypes.view_contenttype', 'sessions.view_session', 'admin.view_logentry',
                 'token_blacklist.view_blacklistedtoken')

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='x_root', email='x@example.com', password='pass')
        self.target = CustomUser.objects.create_user(username='x_target', password='pass', role='technician',
                                                     email='xt@example.com')
        self.group = Group.objects.create(name='Lecteurs')
        self.client.force_login(self.root)

    def test_never_offered(self):
        for url in (reverse('group_create'), reverse('group_edit', args=[self.group.pk]), reverse('user_create'),
                    reverse('user_edit', args=[self.target.pk])):
            html = self.client.get(url).content.decode()
            self.assertIn('data-module="maintenance"', html)
            for label in self.TECHNICAL:
                with self.subTest(url=url, label=label):
                    self.assertNotIn(f'data-module="{label.partition(".")[0]}"', html)
                    self.assertNotIn(f'data-code="{label}"', html)
        html = self.client.get(reverse('user_detail', args=[self.target.pk])).content.decode()
        self.assertIn(perms.CLIENT_VIEW, html)
        for label in self.TECHNICAL:
            with self.subTest(ecran='droit temporaire', label=label):
                self.assertNotIn(label, html)

    def test_refused_when_sent_anyway(self):
        for label in self.TECHNICAL:
            with self.subTest(label=label):
                response = self.client.post(reverse('group_edit', args=[self.group.pk]),
                                            {'name': 'Lecteurs', 'permissions': [str(permission(label).pk)]})
                self.assertEqual(response.status_code, 200)
                self.assertIn('permissions', response.context['form'].errors)
                self.assertFalse(self.group.permissions.exists())

    def test_already_given_are_kept_and_shown_on_the_user(self):
        held = permission('sessions.view_session')
        self.group.permissions.add(held)
        self.target.user_permissions.add(held)
        self.client.post(reverse('group_edit', args=[self.group.pk]),
                         {'name': 'Lecteurs', 'permissions': [str(permission(perms.CLIENT_VIEW).pk)]})
        self.assertEqual(set(self.group.permissions.all()), {held, permission(perms.CLIENT_VIEW)})
        response = self.client.post(reverse('user_edit', args=[self.target.pk]), account_data(
            self.target, user_permissions=[str(permission(perms.CLIENT_VIEW).pk)]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(fresh(self.target).user_permissions.all()), {held, permission(perms.CLIENT_VIEW)})
        codes = {row['code'] for module in effective_rights(fresh(self.target)) for row in module['permissions']}
        self.assertIn('sessions.view_session', codes)


@override_settings(**FAST)
class RolesMenuTestCase(TestCase):

    def menu(self, user):
        self.client.force_login(user)
        return self.client.get(reverse('my_profile')).content.decode()

    def test_roles_link_follows_view_group(self):
        link = f'href="{reverse("group_list")}"'
        self.assertNotIn(link, self.menu(bare_user('m_none', role='manager')))
        self.assertIn(link, self.menu(bare_user('m_reader', perms.GROUP_VIEW, role='manager')))
        self.assertIn(link, self.menu(CustomUser.objects.create_user(username='m_admin', password='pass',
                                                                     role='admin')))
        self.assertNotIn(link, self.menu(CustomUser.objects.create_user(username='m_manager', password='pass',
                                                                        role='manager')))


@override_settings(**FAST)
class AccountSaveServiceTestCase(TestCase):
    """accounts.rights.check_account_save appelé sans les écrans (groupes et permissions non saisis)."""

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='s_root', email='r@example.com', password='pass')
        self.target = CustomUser.objects.create_user(username='s_target', password='pass', role='manager')
        # Gère les droits et possède ce que donne le rôle Gestionnaire, mais pas l'interface terrain.
        self.actor = bare_user('s_actor', perms.MANAGE_USER_PERMISSIONS,
                               *perms.DEFAULT_GROUP_PERMISSIONS[perms.GROUP_MANAGER], role='manager')

    def test_a_default_group_is_granted_like_any_group(self):
        technicians = Group.objects.get(name=perms.GROUP_TECHNICIAN)
        wanted = [technicians, *self.target.groups.all()]
        with self.assertRaises(rights.RightsError):
            rights.check_account_save(self.actor, self.target, flags={'is_active': True}, groups=wanted)
        rights.check_account_save(self.root, self.target, flags={'is_active': True}, groups=wanted)

    def test_creation_only_counts_unusual_statuses(self):
        new = CustomUser(username='s_new')
        rights.check_account_save(bare_user('s_nobody'), new,
                                  flags={'is_active': True, 'is_superuser': False, 'is_staff': False})
        with self.assertRaises(rights.RightsError):
            rights.check_account_save(self.actor, new, flags={'is_active': True, 'is_staff': True})


@override_settings(**FAST)
class ReservedGroupNameTestCase(TestCase):

    def test_default_name_stays_reserved_even_if_the_group_is_gone(self):
        Group.objects.filter(name=perms.GROUP_TECHNICIAN).delete()
        self.client.force_login(CustomUser.objects.create_user(username='r_admin', password='pass', role='admin'))
        response = self.client.post(reverse('group_create'), {'name': perms.GROUP_TECHNICIAN, 'permissions': []})
        self.assertEqual(response.status_code, 200)
        self.assertIn('name', response.context['form'].errors)
        self.assertFalse(Group.objects.filter(name=perms.GROUP_TECHNICIAN).exists())
