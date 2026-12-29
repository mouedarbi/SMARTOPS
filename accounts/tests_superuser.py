"""
Fichier : tests_superuser.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Décision P3 du chantier « Permissions » : un superutilisateur est créé avec le rôle
              « admin » par défaut (au lieu de « technician »), sans écraser un rôle donné explicitement.
"""

import os
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from accounts import permissions as perms
from accounts.models import CustomUser


class CreateSuperuserRoleTestCase(TestCase):

    def test_create_superuser_defaults_to_admin_role(self):
        root = CustomUser.objects.create_superuser(username='p3_root', email='root@example.com', password='x')
        self.assertEqual(CustomUser.objects.get(pk=root.pk).role, 'admin')

    def test_create_superuser_joins_administrator_group(self):
        root = CustomUser.objects.create_superuser(username='p3_group', email='root@example.com', password='x')
        self.assertEqual(set(root.groups.values_list('name', flat=True)), {perms.GROUP_ADMINISTRATOR})

    def test_explicit_role_is_kept(self):
        root = CustomUser.objects.create_superuser(username='p3_manager', email='m@example.com', password='x',
                                                   role='manager')
        self.assertEqual(CustomUser.objects.get(pk=root.pk).role, 'manager')

    def test_create_user_default_role_is_unchanged(self):
        user = CustomUser.objects.create_user(username='p3_user', password='x')
        self.assertEqual(CustomUser.objects.get(pk=user.pk).role, 'technician')
        self.assertFalse(user.is_superuser)

    def test_createsuperuser_command_defaults_to_admin_role(self):
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_PASSWORD': 'Une-phrase-de-passe-longue-42'}):
            call_command('createsuperuser', interactive=False, username='p3_cli', email='cli@example.com',
                         verbosity=0)
        root = CustomUser.objects.get(username='p3_cli')
        self.assertTrue(root.is_superuser)
        self.assertEqual(root.role, 'admin')
