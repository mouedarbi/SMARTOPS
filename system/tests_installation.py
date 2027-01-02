"""
Fichier : tests_installation.py
Projet : SMARTOPS (Core Application)
Application : system
Description : Une installation faite avec la seule commande `migrate` est complète, y compris sous MySQL sans tables de
              fuseaux horaires.
"""

from django.contrib import admin
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser

CACHE_TABLE = 'smartops_cache'


class CacheTableTestCase(TransactionTestCase):

    def test_migrate_creates_the_cache_table(self):
        self.addCleanup(call_command, 'createcachetable', verbosity=0)
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS {CACHE_TABLE}')
        call_command('migrate', verbosity=0)
        self.assertIn(CACHE_TABLE, connection.introspection.table_names())
        call_command('migrate', verbosity=0)  # table déjà là : sans effet


@override_settings(SECURE_SSL_REDIRECT=False)
class AdminDatesTestCase(TestCase):

    def test_no_page_needs_the_time_zone_tables_of_mysql(self):
        """`date_hierarchy` convertit les dates en SQL : erreur 500 sous MySQL sans tables de fuseaux horaires."""
        self.assertEqual([model.__name__ for model, page in admin.site._registry.items() if page.date_hierarchy], [])

    def test_pages_open(self):
        self.client.force_login(CustomUser.objects.create_superuser('inst_root', 'r@example.com', 'pass'))
        for name in ('axes_accesslog', 'axes_accessattempt', 'axes_accessfailurelog', 'schedule_event'):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(f'admin:{name}_changelist')).status_code, 200)
