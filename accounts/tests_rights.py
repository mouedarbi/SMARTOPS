"""
Fichier : tests_rights.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Règles anti-escalade des droits, dans le service (accounts.rights) et dans l'admin Django :
              - il faut manage_user_permissions (utilisateurs) ou manage_groups (groupes) ;
              - seul un superutilisateur touche is_superuser / is_staff ;
              - personne ne modifie ses propres droits ;
              - on n'accorde que ce qu'on possède en permanent ;
              - on ne retire pas le dernier superutilisateur actif.
"""

from django.contrib.auth.models import Group, Permission
from django.forms import MultiWidget
from django.test import TestCase, override_settings

from accounts import permissions as perms
from accounts import rights
from accounts.models import CustomUser, PermissionChange
from accounts.rights import RightsError


def permission(label):
    app_label, codename = label.split('.')
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def fresh(user):
    return CustomUser.objects.get(pk=user.pk)


class RightsFixtureMixin:

    def setUp(self):
        # Superutilisateur unique (rôle admin → groupe Administrateur).
        self.root = CustomUser.objects.create_superuser(username='r_root', email='root@example.com', password='x')
        # Administrateur non superutilisateur : a manage_user_permissions et manage_groups (groupe Administrateur),
        # mais pas delete_maintenanceticket (aucun groupe ne l'a).
        self.admin = CustomUser.objects.create_user(username='r_admin', password='x', role='admin', is_staff=True)
        self.manager = CustomUser.objects.create_user(username='r_manager', password='x', role='manager')
        self.target = CustomUser.objects.create_user(username='r_target', password='x', role='technician')
        self.crew = Group.objects.create(name='Équipe')
        self.with_delete = Group.objects.create(name='Suppression des tickets')
        self.with_delete.permissions.add(permission(perms.TICKET_DELETE))


class ServiceRulesTestCase(RightsFixtureMixin, TestCase):

    def test_managing_user_rights_requires_manage_user_permissions(self):
        with self.assertRaises(RightsError):
            rights.add_user_to_group(fresh(self.manager), fresh(self.target), self.crew)
        self.assertFalse(fresh(self.target).groups.filter(pk=self.crew.pk).exists())
        rights.add_user_to_group(fresh(self.admin), fresh(self.target), self.crew)
        self.assertTrue(fresh(self.target).groups.filter(pk=self.crew.pk).exists())

    def test_managing_group_permissions_requires_manage_groups(self):
        with self.assertRaises(RightsError):
            rights.grant_group_permission(fresh(self.manager), self.crew, perms.CLIENT_VIEW)
        self.assertFalse(self.crew.permissions.exists())
        rights.grant_group_permission(fresh(self.admin), self.crew, perms.CLIENT_VIEW)
        self.assertTrue(self.crew.permissions.filter(codename='view_client').exists())

    def test_only_a_superuser_changes_superuser_and_staff_flags(self):
        for flag in ('is_staff', 'is_superuser'):
            with self.subTest(flag=flag):
                with self.assertRaises(RightsError):
                    rights.set_user_flags(fresh(self.admin), fresh(self.target), **{flag: True})
                self.assertFalse(getattr(fresh(self.target), flag))
        rights.set_user_flags(fresh(self.root), fresh(self.target), is_staff=True)
        self.assertTrue(fresh(self.target).is_staff)
        # is_active n'est pas réservé au superutilisateur.
        rights.set_user_flags(fresh(self.admin), fresh(self.target), is_active=False)
        self.assertFalse(fresh(self.target).is_active)

    def test_nobody_changes_their_own_rights(self):
        with self.assertRaises(RightsError):
            rights.add_user_to_group(fresh(self.root), fresh(self.root), self.crew)
        with self.assertRaises(RightsError):
            rights.set_user_flags(fresh(self.root), fresh(self.root), is_staff=False)
        with self.assertRaises(RightsError):
            rights.grant_user_permission(fresh(self.admin), fresh(self.admin), perms.CLIENT_VIEW)
        administrators = Group.objects.get(name=perms.GROUP_ADMINISTRATOR)
        with self.assertRaises(RightsError):  # un groupe dont on est membre = ses propres droits
            rights.revoke_group_permission(fresh(self.admin), administrators, perms.CLIENT_VIEW)
        self.assertFalse(fresh(self.root).groups.filter(pk=self.crew.pk).exists())
        self.assertTrue(fresh(self.root).is_staff)
        self.assertFalse(fresh(self.admin).user_permissions.exists())
        self.assertTrue(administrators.permissions.filter(codename='view_client').exists())

    def test_only_owned_permanent_permissions_are_granted(self):
        admin = fresh(self.admin)
        self.assertFalse(admin.has_perm(perms.TICKET_DELETE))
        with self.assertRaises(RightsError):
            rights.grant_user_permission(admin, fresh(self.target), perms.TICKET_DELETE)
        with self.assertRaises(RightsError):
            rights.add_user_to_group(fresh(self.admin), fresh(self.target), self.with_delete)
        with self.assertRaises(RightsError):
            rights.grant_group_permission(fresh(self.admin), self.crew, perms.TICKET_DELETE)
        self.assertFalse(fresh(self.target).has_perm(perms.TICKET_DELETE))
        self.assertFalse(self.crew.permissions.exists())
        # Ce qu'il possède, il peut l'accorder ; le superutilisateur possède tout.
        rights.grant_user_permission(fresh(self.admin), fresh(self.target), perms.CLIENT_VIEW)
        rights.add_user_to_group(fresh(self.root), fresh(self.target), self.with_delete)
        self.assertTrue(fresh(self.target).has_perm(perms.TICKET_DELETE))

    def test_last_active_superuser_cannot_be_removed(self):
        # Retirer is_superuser au dernier exigerait un autre superutilisateur actif : seul is_active peut l'atteindre.
        with self.assertRaises(RightsError):
            rights.set_user_flags(fresh(self.admin), fresh(self.root), is_active=False)
        self.assertTrue(fresh(self.root).is_active)
        second = CustomUser.objects.create_superuser(username='r_root2', email='r2@example.com', password='x')
        rights.set_user_flags(fresh(second), fresh(self.root), is_superuser=False)  # il en reste un
        self.assertFalse(fresh(self.root).is_superuser)
        with self.assertRaises(RightsError):  # second est désormais le dernier
            rights.set_user_flags(fresh(self.admin), fresh(second), is_active=False)
        self.assertTrue(fresh(second).is_active)

    def test_inactive_or_deleted_superuser_does_not_count(self):
        second = CustomUser.objects.create_superuser(username='r_root3', email='r3@example.com', password='x')
        CustomUser.objects.filter(pk=second.pk).update(is_active=False)
        with self.assertRaises(RightsError):
            rights.set_user_flags(fresh(self.admin), fresh(self.root), is_active=False)
        CustomUser.objects.filter(pk=second.pk).update(is_active=True, is_deleted=True,
                                                       deleted_at='2026-01-01T00:00:00Z')
        with self.assertRaises(RightsError):
            rights.set_user_flags(fresh(self.admin), fresh(self.root), is_active=False)

    def test_service_changes_are_recorded_with_their_author(self):
        rights.add_user_to_group(fresh(self.admin), fresh(self.target), self.crew)
        change = PermissionChange.objects.get(user=self.target, kind=PermissionChange.USER_GROUP, value='Équipe')
        self.assertEqual((change.actor, change.actor_label), (self.admin, 'r_admin'))

    def test_refused_change_records_nothing(self):
        before = PermissionChange.objects.count()
        with self.assertRaises(RightsError):
            rights.add_user_to_group(fresh(self.manager), fresh(self.target), self.crew)
        self.assertEqual(PermissionChange.objects.count(), before)


def admin_form_data(response):
    """Données POST reproduisant le formulaire d'admin tel qu'affiché (pour n'en changer qu'un champ)."""
    form = response.context['adminform'].form
    data = {}
    for name, field in form.fields.items():
        if field.disabled:
            continue
        value = form[name].value()
        if isinstance(field.widget, MultiWidget):
            for index, part in enumerate(field.widget.decompress(value)):
                data[f'{name}_{index}'] = '' if part is None else str(part)
        elif isinstance(value, bool):
            if value:
                data[name] = 'on'
        elif isinstance(value, (list, tuple)):
            data[name] = [str(item) for item in value]
        elif value is not None:
            data[name] = str(value)
    return data


@override_settings(SECURE_SSL_REDIRECT=False)
class AdminRulesTestCase(RightsFixtureMixin, TestCase):

    def user_url(self, user):
        return f'/admin/accounts/customuser/{user.pk}/change/'

    def post_user(self, actor, user, **changes):
        self.client.force_login(actor)
        response = self.client.get(self.user_url(user))
        self.assertEqual(response.status_code, 200)
        data = admin_form_data(response)
        for name, value in changes.items():
            if value is False:
                data.pop(name, None)
            elif value is True:
                data[name] = 'on'
            else:
                data[name] = value
        return self.client.post(self.user_url(user), data)

    def assertRefused(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['adminform'].form.errors)

    def test_unchanged_form_is_accepted(self):
        self.assertEqual(self.post_user(self.admin, self.target).status_code, 302)

    def test_managing_user_rights_requires_manage_user_permissions(self):
        staff = CustomUser.objects.create_user(username='r_staff', password='x', role='technician', is_staff=True)
        staff.user_permissions.add(permission(perms.USER_VIEW), permission(perms.USER_CHANGE))
        self.assertRefused(self.post_user(staff, self.target, groups=[str(self.crew.pk)]))
        self.assertFalse(fresh(self.target).groups.filter(pk=self.crew.pk).exists())

    def test_only_a_superuser_changes_superuser_and_staff_flags(self):
        for flag in ('is_staff', 'is_superuser'):
            with self.subTest(flag=flag):
                self.assertRefused(self.post_user(self.admin, self.target, **{flag: True}))
                self.assertFalse(getattr(fresh(self.target), flag))
        self.assertEqual(self.post_user(self.root, self.target, is_staff=True).status_code, 302)
        self.assertTrue(fresh(self.target).is_staff)
        change = PermissionChange.objects.get(user=self.target, value='is_staff')
        self.assertEqual(change.actor, self.root)  # auteur fourni par le middleware

    def test_nobody_changes_their_own_rights(self):
        groups = [str(pk) for pk in self.root.groups.values_list('pk', flat=True)] + [str(self.crew.pk)]
        self.assertRefused(self.post_user(self.root, self.root, groups=groups))
        self.assertFalse(fresh(self.root).groups.filter(pk=self.crew.pk).exists())

    def test_only_owned_permanent_permissions_are_granted(self):
        current = [str(pk) for pk in self.target.groups.values_list('pk', flat=True)]
        self.assertRefused(self.post_user(self.admin, self.target, groups=current + [str(self.with_delete.pk)]))
        self.assertRefused(self.post_user(self.admin, self.target,
                                          user_permissions=[str(permission(perms.TICKET_DELETE).pk)]))
        self.assertFalse(fresh(self.target).has_perm(perms.TICKET_DELETE))

    def test_default_role_group_follows_the_same_rules(self):
        """Donner le groupe Administrateur (rôle mobile « admin ») est une attribution de groupe comme une autre."""
        staff = CustomUser.objects.create_user(username='r_staff2', password='x', role='technician', is_staff=True)
        staff.user_permissions.add(permission(perms.USER_VIEW), permission(perms.USER_CHANGE),
                                   permission(perms.MANAGE_USER_PERMISSIONS))
        administrators = Group.objects.get(name=perms.GROUP_ADMINISTRATOR)
        current = [str(pk) for pk in self.target.groups.values_list('pk', flat=True)]
        self.assertRefused(self.post_user(staff, self.target, groups=current + [str(administrators.pk)]))
        self.assertEqual(fresh(self.target).role, 'technician')

    def test_last_active_superuser_cannot_be_removed(self):
        self.assertRefused(self.post_user(self.admin, self.root, is_active=False))
        self.assertTrue(fresh(self.root).is_active)

    def group_url(self, group):
        return f'/admin/auth/group/{group.pk}/change/'

    def group_manager(self, username):
        user = CustomUser.objects.create_user(username=username, password='x', role='technician', is_staff=True)
        user.user_permissions.add(permission(perms.MANAGE_GROUPS), permission(perms.GROUP_VIEW),
                                  permission(perms.GROUP_CHANGE), permission(perms.CLIENT_VIEW))
        return user

    def post_group(self, actor, group, permission_labels):
        self.client.force_login(actor)
        return self.client.post(self.group_url(group), {
            'name': group.name,
            'permissions': [str(permission(label).pk) for label in permission_labels],
        })

    def test_group_permissions_only_owned(self):
        actor = self.group_manager('r_groups')
        self.assertEqual(self.post_group(actor, self.crew, [perms.CLIENT_VIEW]).status_code, 302)
        self.assertRefused(self.post_group(actor, self.crew, [perms.CLIENT_VIEW, perms.TICKET_DELETE]))
        self.assertFalse(self.crew.permissions.filter(codename='delete_maintenanceticket').exists())

    def test_group_of_which_one_is_a_member(self):
        actor = self.group_manager('r_groups_member')
        actor.groups.add(self.crew)
        self.assertRefused(self.post_group(actor, self.crew, [perms.CLIENT_VIEW]))
        self.assertFalse(self.crew.permissions.exists())

    def test_group_permissions_require_manage_groups(self):
        actor = self.group_manager('r_groups_nomanage')
        actor.user_permissions.remove(permission(perms.MANAGE_GROUPS))
        self.assertRefused(self.post_group(actor, self.crew, [perms.CLIENT_VIEW]))
        self.assertFalse(self.crew.permissions.exists())
