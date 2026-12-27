"""
Fichier : tests_permissions.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Socle des permissions Django (chantier « Permissions », phase 1) : constantes de
              accounts/permissions.py et permissions métier déclarées dans les modèles.
"""

from django.apps import apps
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from accounts import permissions as perms


def split(permission):
    app_label, codename = permission.split('.')
    return app_label, codename


class PermissionConstantsTestCase(TestCase):

    def test_every_constant_names_an_existing_permission(self):
        """Une constante qui ne correspond à aucune permission en base protégerait une vue avec un droit introuvable."""
        self.assertTrue(perms.all_permissions())
        for permission in perms.all_permissions():
            with self.subTest(permission=permission):
                app_label, codename = split(permission)
                self.assertTrue(
                    Permission.objects.filter(content_type__app_label=app_label, codename=codename).exists())

    def test_business_permissions_are_declared_on_their_model(self):
        for permission, model_label in perms.BUSINESS_PERMISSIONS:
            with self.subTest(permission=permission):
                app_label, codename = split(permission)
                model = apps.get_model(model_label)
                self.assertIn(codename, [code for code, _name in model._meta.permissions])
                self.assertTrue(Permission.objects.filter(
                    content_type=ContentType.objects.get_for_model(model), codename=codename).exists())

    def test_business_permissions_are_listed_once(self):
        listed = [permission for permission, _model in perms.BUSINESS_PERMISSIONS]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(len(listed), 11)
