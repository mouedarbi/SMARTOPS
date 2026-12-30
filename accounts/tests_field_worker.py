"""
Fichier : tests_field_worker.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Statut « Intervenant terrain » (is_field_worker, décisions D4bis et Q2, phase 4) : indépendant des droits,
              il pilote le profil Technicien ; pendant la transition il suit le rôle (devenir technicien → vrai, quitter
              ce rôle → faux) ; il est protégé tant que des interventions sont ouvertes ; la migration l'initialise.
"""

from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from accounts.models import CustomUser
from inventory.models import Building, Client, Equipment, EquipmentType
from maintenance.models import MaintenanceTicket, Technician

BEFORE = ('accounts', '0011_technicien_sans_types_intervention')
FIELD_WORKER_MIGRATION = ('accounts', '0012_intervenant_terrain')


def reload(user):
    return CustomUser.objects.get(pk=user.pk)


class FieldWorkerSyncTestCase(TestCase):

    def test_technician_role_makes_a_field_worker_with_a_profile(self):
        user = CustomUser.objects.create_user(username='fw_tech', password='pass', role='technician')
        self.assertTrue(reload(user).is_field_worker)
        self.assertTrue(Technician.objects.get(user=user).is_active)

    def test_other_roles_and_superuser_are_not_field_workers(self):
        users = [CustomUser.objects.create_user(username=f'fw_{role}', password='pass', role=role)
                 for role in ('admin', 'manager')]
        users.append(CustomUser.objects.create_superuser(username='fw_root', email='r@example.com', password='pass'))
        for user in users:
            with self.subTest(user=user.username):
                self.assertFalse(reload(user).is_field_worker)
                self.assertFalse(Technician.objects.filter(user=user).exists())

    def test_leaving_the_technician_role_removes_the_status(self):
        user = CustomUser.objects.create_user(username='fw_leave', password='pass', role='technician')
        user = reload(user)
        user.role = 'manager'
        user.save()
        self.assertFalse(reload(user).is_field_worker)
        self.assertFalse(Technician.objects.get(user=user).is_active)

    def test_becoming_technician_sets_the_status(self):
        user = reload(CustomUser.objects.create_user(username='fw_become', password='pass', role='manager'))
        user.role = 'technician'
        user.save()
        self.assertTrue(reload(user).is_field_worker)
        self.assertTrue(Technician.objects.get(user=user).is_active)

    def test_saving_only_the_role_also_saves_the_status(self):
        user = reload(CustomUser.objects.create_user(username='fw_fields', password='pass', role='technician'))
        user.role = 'manager'
        user.save(update_fields=['role'])
        self.assertFalse(reload(user).is_field_worker)

    def test_status_is_independent_of_the_other_roles(self):
        """Un gestionnaire peut être intervenant terrain : profil Technicien, gardé s'il devient administrateur."""
        user = CustomUser.objects.create_user(username='fw_mgr', password='pass', role='manager', is_field_worker=True)
        self.assertTrue(Technician.objects.get(user=user).is_active)
        user = reload(user)
        user.role = 'admin'
        user.save()
        self.assertTrue(reload(user).is_field_worker)
        user = reload(user)
        user.is_field_worker = False
        user.save()
        self.assertFalse(Technician.objects.get(user=user).is_active)

    def test_only_field_workers_can_hold_a_technician_profile(self):
        self.assertEqual(Technician._meta.get_field('user').get_limit_choices_to(), {'is_field_worker': True})
        worker = CustomUser.objects.create_user(username='fw_choice', password='pass', role='manager',
                                                is_field_worker=True)
        other = CustomUser.objects.create_user(username='fw_other', password='pass', role='technician')
        CustomUser.objects.filter(pk=other.pk).update(is_field_worker=False)
        from django.forms import modelform_factory
        choices = modelform_factory(Technician, fields=['user'])().fields['user'].queryset
        self.assertIn(worker, choices)
        self.assertNotIn(other, choices)


class FieldWorkerProtectionTestCase(TestCase):
    """Un intervenant terrain qui a des interventions ouvertes garde son statut et son compte actif."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='fw_busy', password='pass', role='technician')
        customer = Client.objects.create(name='Client FW', address='Rue 1')
        building = Building.objects.create(client=customer, name='Lieu FW', address='Rue 1')
        equipment = Equipment.objects.create(building=building, name='Appareil FW', serial_number='SN-FW',
                                             equipment_type=EquipmentType.objects.create(name='Type FW'),
                                             installed_at=date(2024, 1, 1))
        start = timezone.now() + timedelta(days=3)
        MaintenanceTicket.objects.create(equipment=equipment, technician=self.user.technician_profile, type='repair',
                                         planned_start=start, planned_end=start + timedelta(hours=1))

    def assertRefusedOn(self, field, **changes):
        user = reload(self.user)
        for name, value in changes.items():
            setattr(user, name, value)
        with self.assertRaises(ValidationError) as caught:
            user.clean()
        self.assertEqual(list(caught.exception.message_dict), [field])

    def test_role_change_is_refused_on_the_role(self):
        self.assertRefusedOn('role', role='manager')

    def test_removing_the_status_is_refused_on_the_status(self):
        self.assertRefusedOn('is_field_worker', is_field_worker=False)

    def test_deactivation_is_refused_on_is_active(self):
        self.assertRefusedOn('is_active', is_active=False)

    def test_a_field_worker_of_another_role_is_protected_too(self):
        user = reload(self.user)
        CustomUser.objects.filter(pk=user.pk).update(role='manager')
        self.assertRefusedOn('is_field_worker', role='manager', is_field_worker=False)

    def test_without_open_intervention_the_change_is_accepted(self):
        MaintenanceTicket.objects.all().delete()
        user = reload(self.user)
        user.is_field_worker = False
        user.clean()


class FieldWorkerMigrationTestCase(TransactionTestCase):
    """Migration 0012 : intervenants terrain = comptes de rôle technicien ; réversible."""

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def test_forward_marks_technicians_and_backward_drops_the_column(self):
        apps = self.migrate(BEFORE)
        User = apps.get_model('accounts', 'CustomUser')
        for role in ('admin', 'manager', 'technician'):
            User.objects.create(username=f'mig_{role}', role=role)
        self.migrate(FIELD_WORKER_MIGRATION)
        self.assertEqual(dict(CustomUser.objects.filter(username__startswith='mig_')
                              .values_list('username', 'is_field_worker')),
                         {'mig_admin': False, 'mig_manager': False, 'mig_technician': True})
        self.migrate(BEFORE)
        with connection.cursor() as cursor:
            columns = [column.name for column in connection.introspection.get_table_description(
                cursor, CustomUser._meta.db_table)]
        self.assertNotIn('is_field_worker', columns)
