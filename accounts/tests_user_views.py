"""
Fichier : tests_user_views.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Phase 2 du chantier « Permissions » : vues de gestion des utilisateurs sous permissions Django.
              Protocole § 6.1 pour chaque vue (anonyme, sans droit, droit individuel, droit via un groupe,
              superutilisateur, compte inactif ou supprimé, groupes par défaut), « Mon profil » (connexion seule
              et aiguillage vers l'interface technicien), et règles anti-escalade appliquées depuis ces écrans.
"""

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import permissions as perms
from accounts.models import CustomUser, PermissionChange

LOGIN = '/auth/login/'


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def bare_user(username, *labels, **extra):
    """Compte sans aucun groupe (ni celui de son rôle), avec seulement les permissions individuelles données."""
    user = CustomUser.objects.create_user(username=username, password='pass', role='technician', **extra)
    user.groups.clear()
    user.user_permissions.add(*[permission(label) for label in labels])
    return user


def account_data(user, **changes):
    data = {'username': user.username, 'first_name': user.first_name, 'last_name': user.last_name,
            'email': user.email or f'{user.username}@example.com', 'language': user.language,
            # Groupes et permissions cochés, comme le navigateur les envoie (phase 11 : plus de rôle).
            'groups': [str(pk) for pk in user.groups.values_list('pk', flat=True)],
            'user_permissions': [str(pk) for pk in user.user_permissions.values_list('pk', flat=True)]}
    if user.is_active:
        data['is_active'] = 'on'
    if user.is_field_worker:  # case du formulaire depuis la phase 10 (E4), cochée comme le ferait le navigateur
        data['is_field_worker'] = 'on'
    for name, value in changes.items():
        if value is None:
            data.pop(name, None)
        else:
            data[name] = value
    return data


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserViewsAccessTestCase(TestCase):
    """§ 6.1 pour user_list, user_create, user_edit, user_delete."""

    # nom → (méthode, permissions exigées, statut en cas d'accès). user_edit ramène à la fiche : lecture exigée (E3).
    VIEWS = {
        'user_list': ('get', (perms.USER_VIEW,), 200),
        'user_create': ('get', (perms.USER_ADD,), 200),
        'user_edit': ('get', (perms.USER_CHANGE, perms.USER_VIEW), 200),
        'user_password': ('get', (perms.USER_CHANGE, perms.USER_VIEW), 200),
        'user_delete': ('post', (perms.USER_DELETE,), 302),
    }

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='v_root', email='root@example.com', password='pass')

    def url(self, name):
        if name == 'user_password':  # compte sans droit : on ne change que le mot de passe d'un compte « en dessous »
            target = CustomUser.objects.create_user(username=f'v_target_{CustomUser.objects.count()}',
                                                    password='pass', role=None)
            return reverse(name, args=[target.pk])
        if name in ('user_edit', 'user_delete'):
            target = CustomUser.objects.create_user(username=f'v_target_{CustomUser.objects.count()}',
                                                    password='pass', role='technician')
            return reverse(name, args=[target.pk])
        return reverse(name)

    def call(self, name, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        method, _perm, _status = self.VIEWS[name]
        url = self.url(name)
        return url, getattr(self.client, method)(url)

    def assertAllowed(self, name, user):
        url, response = self.call(name, user)
        self.assertEqual(response.status_code, self.VIEWS[name][2], url)
        if response.status_code == 302:
            self.assertEqual(response.url, reverse('user_list'))

    def test_anonymous_is_sent_to_login(self):
        for name in self.VIEWS:
            with self.subTest(view=name):
                url, response = self.call(name)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, f'{LOGIN}?next={url}')

    def test_without_permission_gets_403(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            for perm in required:
                with self.subTest(view=name, missing=perm):
                    # Toutes les autres permissions du module, sauf celle-ci.
                    others = [p for p in (perms.USER_VIEW, perms.USER_ADD, perms.USER_CHANGE, perms.USER_DELETE)
                              if p != perm]
                    user = bare_user(f'v_none_{name}_{perm.rsplit(".", 1)[1]}', *others)
                    self.assertEqual(self.call(name, user)[1].status_code, 403)

    def test_individual_permission(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name):
                self.assertAllowed(name, bare_user(f'v_ind_{name}', *required))

    def test_permission_through_a_group(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name):
                group = Group.objects.create(name=f'Groupe {name}')
                group.permissions.add(*[permission(perm) for perm in required])
                user = bare_user(f'v_grp_{name}')
                user.groups.add(group)
                self.assertAllowed(name, user)

    def test_superuser(self):
        for name in self.VIEWS:
            with self.subTest(view=name):
                self.assertAllowed(name, self.root)

    def test_inactive_or_deleted_user_with_permission_is_refused(self):
        for name, (_method, required, _status) in self.VIEWS.items():
            with self.subTest(view=name, account='inactif'):
                user = bare_user(f'v_off_{name}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_active=False)
                url, response = self.call(name, user)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
            with self.subTest(view=name, account='supprimé'):
                user = bare_user(f'v_del_{name}', *required)
                CustomUser.objects.filter(pk=user.pk).update(is_deleted=True, deleted_at='2026-01-01T00:00:00Z')
                self.assertEqual(self.call(name, user)[1].status_code, 403)

    def test_default_groups_keep_current_behaviour(self):
        admin = CustomUser.objects.create_user(username='v_admin', password='pass', role='admin')
        manager = CustomUser.objects.create_user(username='v_manager', password='pass', role='manager')
        tech = CustomUser.objects.create_user(username='v_tech', password='pass', role='technician')
        for name in self.VIEWS:
            with self.subTest(view=name, group='Administrateur'):
                self.assertAllowed(name, admin)
            for user in (manager, tech):
                with self.subTest(view=name, group=user.role):
                    self.assertEqual(self.call(name, user)[1].status_code, 403)

    def test_delete_still_requires_post(self):
        user = bare_user('v_get_delete', perms.USER_DELETE)
        self.client.force_login(user)
        target = CustomUser.objects.create_user(username='v_get_target', password='pass')
        self.assertEqual(self.client.get(reverse('user_delete', args=[target.pk])).status_code, 405)

    def test_required_permissions_are_declared(self):
        from accounts import views
        expected = {'user_list': (perms.USER_VIEW,), 'user_create': (perms.USER_ADD,),
                    'user_edit': (perms.USER_CHANGE, perms.USER_VIEW), 'user_delete': (perms.USER_DELETE,),
                    'user_password': (perms.USER_CHANGE, perms.USER_VIEW), 'my_profile': ()}
        for name, required in expected.items():
            with self.subTest(view=name):
                self.assertEqual(getattr(views, name).required_permissions, required)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MyProfileAccessTestCase(TestCase):
    """« Mon profil » : connexion seule ; aiguillage vers l'interface technicien (D1, D9)."""

    def get(self, user=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(reverse('my_profile'))

    def test_anonymous_is_sent_to_login(self):
        response = self.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"{LOGIN}?next={reverse('my_profile')}")

    def test_default_groups_keep_current_behaviour(self):
        for role in ('admin', 'manager'):
            with self.subTest(role=role):
                user = CustomUser.objects.create_user(username=f'p_{role}', password='pass', role=role)
                self.assertEqual(self.get(user).status_code, 200)
        tech = CustomUser.objects.create_user(username='p_tech', password='pass', role='technician')
        response = self.get(tech)
        self.assertRedirects(response, reverse('technician_profile'), fetch_redirect_response=False)
        root = CustomUser.objects.create_superuser(username='p_root', email='r@example.com', password='pass')
        self.assertEqual(self.get(root).status_code, 200)

    def test_routing_follows_permissions_not_role(self):
        portal_only = bare_user('p_portal', perms.TECHNICIAN_PORTAL_ACCESS)
        self.assertRedirects(self.get(portal_only), reverse('technician_profile'), fetch_redirect_response=False)
        both = bare_user('p_both', perms.TECHNICIAN_PORTAL_ACCESS, perms.DASHBOARD_VIEW)
        self.assertEqual(self.get(both).status_code, 200)
        nothing = bare_user('p_nothing')  # connexion seule : son profil reste accessible
        self.assertEqual(self.get(nothing).status_code, 200)

    def test_inactive_or_deleted_user_is_refused(self):
        inactive = bare_user('p_off', perms.DASHBOARD_VIEW)
        CustomUser.objects.filter(pk=inactive.pk).update(is_active=False)
        response = self.get(inactive)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(f'{LOGIN}?next='))
        deleted = bare_user('p_del', perms.DASHBOARD_VIEW)
        CustomUser.objects.filter(pk=deleted.pk).update(is_deleted=True, deleted_at='2026-01-01T00:00:00Z')
        self.assertEqual(self.get(deleted).status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserScreensRightsTestCase(TestCase):
    """Règles anti-escalade appliquées aux changements de rôle et de statut faits depuis ces écrans."""

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='s_root', email='root@example.com', password='pass')
        self.admin = CustomUser.objects.create_user(username='s_admin', password='pass', role='admin',
                                                    email='admin@example.com')
        self.target = CustomUser.objects.create_user(username='s_target', password='pass', role='technician',
                                                     email='target@example.com')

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

    def fresh(self, user):
        return CustomUser.objects.get(pk=user.pk)

    def test_editing_identity_needs_no_rights_management(self):
        editor = bare_user('s_editor', perms.USER_VIEW, perms.USER_CHANGE)
        response = self.edit(editor, self.target, first_name='Nouveau')
        self.assertRedirects(response, reverse('user_detail', args=[self.target.pk]), fetch_redirect_response=False)
        self.assertEqual(self.fresh(self.target).first_name, 'Nouveau')

    def test_groups_or_status_change_needs_manage_user_permissions(self):
        editor = bare_user('s_editor2', perms.USER_VIEW, perms.USER_CHANGE)
        managers = Group.objects.get(name=perms.GROUP_MANAGER)
        # Sans la gestion des droits, les groupes ne sont pas proposés : ceux envoyés quand même sont ignorés.
        self.assertEqual(self.edit(editor, self.target, groups=[str(managers.pk)]).status_code, 302)
        self.assertRefused(self.edit(editor, self.target, is_active=None))
        target = self.fresh(self.target)
        self.assertEqual((target.role, target.is_active), ('technician', True))
        self.assertEqual(list(target.groups.values_list('name', flat=True)), [perms.GROUP_TECHNICIAN])

    def test_nobody_changes_their_own_groups_or_status(self):
        managers = Group.objects.get(name=perms.GROUP_MANAGER)
        # Ses propres droits sont en lecture seule : les valeurs envoyées quand même sont ignorées.
        self.assertLocked(self.admin, self.admin, 'Personne ne peut modifier ses propres droits.')
        self.edit(self.admin, self.admin, groups=[str(managers.pk)])
        self.edit(self.admin, self.admin, is_active=None)
        admin = self.fresh(self.admin)
        self.assertEqual((admin.role, admin.is_active), ('admin', True))
        # Son identité, il peut la modifier.
        self.assertEqual(self.edit(self.admin, self.admin, first_name='Moi').status_code, 302)

    def test_ignored_rights_are_announced(self):
        """Droits verrouillés envoyés quand même : le message le dit ; rien à signaler sans tentative."""
        url = reverse('user_edit', args=[self.admin.pk])
        self.client.force_login(self.admin)
        response = self.client.post(url, account_data(self.admin, first_name='Léa'), follow=True)
        self.assertNotContains(response, 'Droits non modifiés')
        extra = [str(Group.objects.get(name='Gestionnaire').pk), *account_data(self.admin)['groups']]
        response = self.client.post(url, account_data(self.admin, groups=extra), follow=True)
        self.assertContains(response, 'Droits non modifiés')
        self.assertFalse(self.admin.groups.filter(name='Gestionnaire').exists())

    def test_only_owned_rights_are_granted(self):
        editor = bare_user('s_editor3', perms.USER_VIEW, perms.USER_CHANGE, perms.MANAGE_USER_PERMISSIONS)
        administrators = str(Group.objects.get(name=perms.GROUP_ADMINISTRATOR).pk)
        self.assertRefused(self.edit(editor, self.target, groups=[administrators]))
        self.assertEqual(self.fresh(self.target).role, 'technician')
        # L'Administrateur possède tout ce que donne le groupe Administrateur : accepté, comme aujourd'hui.
        self.assertEqual(self.edit(self.admin, self.target, groups=[administrators]).status_code, 302)
        self.assertEqual(self.fresh(self.target).role, 'admin')

    def test_last_superuser_cannot_be_deactivated(self):
        # Les droits d'un superutilisateur sont en lecture seule pour qui n'est pas superutilisateur.
        self.assertLocked(self.admin, self.root, "Seul un superutilisateur peut modifier les droits")
        self.edit(self.admin, self.root, is_active=None)
        self.assertTrue(self.fresh(self.root).is_active)

    def test_last_superuser_cannot_be_deleted(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('user_delete', args=[self.root.pk]), follow=True)
        self.assertContains(response, "Seul un superutilisateur peut modifier les droits d&#x27;un superutilisateur.")
        root = self.fresh(self.root)
        self.assertFalse(root.is_deleted)
        self.assertTrue(root.is_active)

    def test_delete_needs_manage_user_permissions(self):
        deleter = bare_user('s_deleter', perms.USER_VIEW, perms.USER_DELETE)
        self.client.force_login(deleter)
        self.client.post(reverse('user_delete', args=[self.target.pk]))
        self.assertFalse(self.fresh(self.target).is_deleted)
        self.client.force_login(self.admin)
        self.client.post(reverse('user_delete', args=[self.target.pk]))
        self.assertTrue(self.fresh(self.target).is_deleted)

    def test_create_with_groups_needs_rights_management(self):
        technicians = str(Group.objects.get(name=perms.GROUP_TECHNICIAN).pk)
        creator = bare_user('s_creator', perms.USER_VIEW, perms.USER_ADD)
        self.client.force_login(creator)
        data = {'username': 's_new', 'email': 'new@example.com', 'language': 'fr', 'is_active': 'on',
                'password': 'Une-phrase-de-passe-42',
                'password_confirm': 'Une-phrase-de-passe-42', 'groups': [technicians]}
        # Sans la gestion des droits : compte créé, sans aucun groupe (les groupes ne sont pas proposés).
        self.assertEqual(self.client.post(reverse('user_create'), data).status_code, 302)
        self.assertFalse(CustomUser.objects.get(username='s_new').groups.exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('user_create'), {**data, 'username': 's_new2',
                                                                    'email': 'n2@example.com'}).status_code, 302)
        self.assertEqual(list(CustomUser.objects.get(username='s_new2').groups.values_list('name', flat=True)),
                         [perms.GROUP_TECHNICIAN])

    def test_status_change_is_recorded_with_its_author(self):
        self.assertEqual(self.edit(self.admin, self.target, is_active=None).status_code, 302)
        change = PermissionChange.objects.get(user=self.target, value='is_active')
        self.assertEqual((change.actor, change.old_value, change.new_value), (self.admin, True, False))
