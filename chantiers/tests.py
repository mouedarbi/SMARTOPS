"""
Fichier : tests.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Tests des chantiers : référence, formulaire, statuts, documents, registre et droits.
"""

import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from inventory.models import Building, Client
from .models import Chantier, FirestopSystem, Position, StandardText, Zone

MEDIA = tempfile.mkdtemp()


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_ROOT=MEDIA,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ChantierTestCase(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_ch', password='x', role='manager')
        self.contractor = Client.objects.create(name='Alibo', address='1 rue A', contact_name='Y. C.', email='a@example.com')
        self.owner = Client.objects.create(name='Janssen', address='2 rue J', contact_name='J.', email='j@example.com')
        self.site = Building.objects.create(client=self.owner, name='Site Beerse', street='Turnhoutseweg',
                                            house_number='30', postal_code='2340', city='Beerse')
        self.client.force_login(self.manager)

    def _chantier(self, **extra):
        data = {'name': 'Calfeutrement bâtiment B', 'client': self.contractor, 'building': self.site}
        data.update(extra)
        return Chantier.objects.create(**data)

    def test_reference_is_sequential_per_year(self):
        year = timezone.localdate().year
        first, second = self._chantier(), self._chantier()
        self.assertEqual(first.reference, f"CH-{year}-001")
        self.assertEqual(second.reference, f"CH-{year}-002")
        first.name = 'Renommé'
        first.save()
        self.assertEqual(Chantier.objects.get(pk=first.pk).reference, f"CH-{year}-001")

    def test_create_with_site_of_another_client(self):
        """Le lieu peut appartenir à un autre client que le donneur d'ordre."""
        response = self.client.post(reverse('chantier_create'), {
            'name': 'Beerse – Janssen Pharma', 'client': self.contractor.pk, 'building': self.site.pk,
            'bosec': 'on', 'planned_start': '2026-12-14', 'planned_end': '2026-12-18', 'description': 'Visite le 12/03.',
        })
        chantier = Chantier.objects.get()
        self.assertRedirects(response, reverse('chantier_detail', args=[chantier.pk]))
        self.assertEqual((chantier.client, chantier.building.client, chantier.bosec, chantier.status, chantier.created_by),
                         (self.contractor, self.owner, True, 'preparation', self.manager))

    def test_end_before_start_is_refused(self):
        response = self.client.post(reverse('chantier_create'), {
            'name': 'X', 'client': self.contractor.pk, 'building': self.site.pk,
            'planned_start': '2026-12-18', 'planned_end': '2026-12-14',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Chantier.objects.exists())

    def test_status_workflow(self):
        chantier = self._chantier()
        url = lambda action: reverse('chantier_status', args=[chantier.pk, action])
        self.client.post(url('finish'))
        chantier.refresh_from_db()
        self.assertEqual(chantier.status, 'preparation')  # pas encore démarré
        for action, expected in (('start', 'in_progress'), ('finish', 'works_done'), ('reopen', 'in_progress')):
            self.client.post(url(action))
            chantier.refresh_from_db()
            self.assertEqual(chantier.status, expected)
        self.assertIsNotNone(chantier.status_changed_at)
        self.assertEqual(self.client.post(url('received')).status_code, 302)
        chantier.refresh_from_db()
        self.assertEqual(chantier.status, 'in_progress')

    def test_received_chantier_is_locked(self):
        chantier = self._chantier(status='received')
        self.client.post(reverse('chantier_update', args=[chantier.pk]), {
            'name': 'Changé', 'client': self.contractor.pk, 'building': self.site.pk})
        chantier.refresh_from_db()
        self.assertEqual(chantier.name, 'Calfeutrement bâtiment B')

    def test_documents_upload_and_type_check(self):
        chantier = self._chantier()
        url = reverse('chantier_document_add', args=[chantier.pk])
        self.client.post(url, {'title': 'Plan niveau 1', 'file': SimpleUploadedFile('plan.pdf', b'%PDF-1.4 test')})
        self.client.post(url, {'title': 'Script', 'file': SimpleUploadedFile('x.exe', b'MZ')})
        self.assertEqual(list(chantier.documents.values_list('title', flat=True)), ['Plan niveau 1'])
        document = chantier.documents.get()
        self.assertEqual(document.uploaded_by, self.manager)
        self.assertTrue(document.file.name.startswith(f"chantiers/{chantier.pk}/documents/"))
        page = self.client.get(reverse('chantier_detail', args=[chantier.pk]) + '?tab=documents')
        self.assertContains(page, 'Plan niveau 1')

    def test_list_filters_and_registry_csv(self):
        self._chantier(name='Avec BOSEC', bosec=True)
        self._chantier(name='Sans BOSEC')
        page = self.client.get(reverse('chantier_list'), {'bosec': '1'})
        self.assertContains(page, 'Avec BOSEC')
        self.assertNotContains(page, 'Sans BOSEC')
        page = self.client.get(reverse('chantier_list'), {'q': 'Beerse'})
        self.assertContains(page, 'Sans BOSEC')
        csv = self.client.get(reverse('chantier_list'), {'export': 'csv'})
        self.assertEqual(csv['Content-Type'], 'text/csv; charset=utf-8')
        content = csv.content.decode('utf-8-sig')
        self.assertIn('Avec BOSEC', content)
        self.assertIn('Site Beerse', content)

    def test_pages_render(self):
        chantier = self._chantier()
        for url in (reverse('chantier_list'), reverse('chantier_create'), reverse('chantier_detail', args=[chantier.pk]),
                    reverse('chantier_update', args=[chantier.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_technician_has_no_access(self):
        chantier = self._chantier()
        technician = CustomUser.objects.create_user(username='tech_ch', password='x', role='technician')
        self.client.force_login(technician)
        for url in (reverse('chantier_list'), reverse('chantier_detail', args=[chantier.pk])):
            self.assertNotEqual(self.client.get(url).status_code, 200, url)


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_ROOT=MEDIA,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class FirestopSystemTestCase(TestCase):
    """Catalogue des systèmes et versions de leurs documents."""

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_cat', password='x', role='manager')
        self.client.force_login(self.manager)

    def test_create_system_with_sorted_ratings(self):
        response = self.client.post(reverse('system_create'), {
            'manufacturer': 'Flamro', 'name': 'Flammotect', 'variant': '2x60mm', 'category': 'board',
            'fire_ratings': ['EI 120', 'EI 60'],
        })
        system = FirestopSystem.objects.get()
        self.assertRedirects(response, reverse('system_detail', args=[system.pk]))
        self.assertEqual(str(system), 'Flamro – Flammotect – 2x60mm')
        self.assertEqual(system.fire_ratings, ['EI 60', 'EI 120'])

    def test_duplicate_system_is_refused(self):
        FirestopSystem.objects.create(manufacturer='Mulcol', name='Multicollar Slim')
        response = self.client.post(reverse('system_create'), {
            'manufacturer': 'Mulcol', 'name': 'Multicollar Slim', 'category': 'collar'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(FirestopSystem.objects.count(), 1)

    def test_document_versions_and_current_document(self):
        system = FirestopSystem.objects.create(manufacturer='Promat', name='Promastop CC')
        url = reverse('system_document_add', args=[system.pk])
        for valid_from, name in (('2024-05-01', 'tds-2024.pdf'), ('2025-07-01', 'tds-2025.pdf')):
            self.client.post(url, {'kind': 'tds', 'valid_from': valid_from, 'file': SimpleUploadedFile(name, b'%PDF')})
        self.client.post(url, {'kind': 'dop', 'valid_from': '2024-01-01', 'file': SimpleUploadedFile('dop.pdf', b'%PDF')})
        self.client.post(url, {'kind': 'tds', 'valid_from': '2024-01-01', 'file': SimpleUploadedFile('x.docx', b'PK')})
        self.assertEqual(system.documents.count(), 3)
        current = system.current_documents()
        self.assertEqual([(d.kind, d.filename) for d in current], [('tds', 'tds-2025.pdf'), ('dop', 'dop.pdf')])
        # À une date passée : la version alors en vigueur.
        from datetime import date
        self.assertEqual([d.filename for d in system.current_documents(on=date(2025, 1, 1))], ['tds-2024.pdf', 'dop.pdf'])
        page = self.client.get(reverse('system_detail', args=[system.pk]))
        self.assertContains(page, 'tds-2024.pdf')

    def test_archive_and_list(self):
        system = FirestopSystem.objects.create(manufacturer='Rockwool', name='Conlit 150 U', category='insulation')
        self.client.post(reverse('system_archive', args=[system.pk]))
        system.refresh_from_db()
        self.assertFalse(system.is_active)
        self.assertNotContains(self.client.get(reverse('system_list')), 'Conlit 150 U')
        self.assertContains(self.client.get(reverse('system_list'), {'archived': '1'}), 'Conlit 150 U')
        self.client.post(reverse('system_restore', args=[system.pk]))
        system.refresh_from_db()
        self.assertTrue(system.is_active)
        for url in (reverse('system_list'), reverse('system_create'), reverse('system_update', args=[system.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ReleveTestCase(TestCase):
    """Relevé : zones, positions numérotées, textes types."""

    def setUp(self):
        self.manager = CustomUser.objects.create_user(username='chef_rel', password='x', role='manager')
        owner = Client.objects.create(name='Janssen', address='2 rue J', contact_name='J.', email='j@example.com')
        site = Building.objects.create(client=owner, name='Site Beerse', city='Beerse')
        self.chantier = Chantier.objects.create(name='Beerse', client=owner, building=site)
        self.system = FirestopSystem.objects.create(manufacturer='Flamro', name='Flammotect', variant='2x60mm',
                                                    fire_ratings=['EI 60', 'EI 120'])
        self.client.force_login(self.manager)

    def _zone(self, **data):
        self.client.post(reverse('zone_add', args=[self.chantier.pk]), {'level': '+1', 'room': 'Local', **data})
        return self.chantier.zones.order_by('-number').first()

    def _position(self, zone, **data):
        payload = {'quantity': 1, 'nature': 'new', 'system': self.system.pk, 'fire_rating': 'EI 60', 'remark': ''}
        payload.update(data)
        return self.client.post(reverse('position_add', args=[zone.pk]), payload)

    def test_zone_and_position_codes(self):
        zone1, zone2 = self._zone(), self._zone(room='Cave')
        self.assertEqual((zone1.code, zone2.code), ('01', '02'))
        self._position(zone1)
        self._position(zone1, quantity=3)
        self._position(zone2)
        self.assertEqual([p.code for p in Position.objects.all()], ['01-001', '01-002', '02-001'])
        page = self.client.get(reverse('chantier_detail', args=[self.chantier.pk]), {'tab': 'releve'})
        self.assertContains(page, '01-002')
        self.assertEqual(page.context['total_quantity'], 5)
        self.assertEqual(page.context['position_count'], 3)

    def test_rating_must_match_system_and_quantity_positive(self):
        zone = self._zone()
        self._position(zone, fire_rating='EI 240')
        self._position(zone, quantity=0)
        self.assertFalse(Position.objects.exists())
        self._position(zone, system='', fire_rating='EI 240')  # système pas encore choisi : libre
        self.assertEqual(Position.objects.count(), 1)

    def test_archived_system_is_not_offered_but_kept(self):
        zone = self._zone()
        self._position(zone)
        position = Position.objects.get()
        self.system.is_active = False
        self.system.save()
        self.assertEqual(self._position(zone).status_code, 302)
        self.assertEqual(Position.objects.count(), 1)  # refusé : système archivé
        response = self.client.post(reverse('position_update', args=[position.pk]), {
            'quantity': 2, 'nature': 'check', 'system': self.system.pk, 'fire_rating': 'EI 120', 'remark': 'ok'})
        self.assertEqual(response.status_code, 302)
        position.refresh_from_db()
        self.assertEqual((position.quantity, position.fire_rating), (2, 'EI 120'))

    def test_delete_only_in_preparation(self):
        zone = self._zone()
        self._position(zone)
        position = Position.objects.get()
        self.client.post(reverse('zone_delete', args=[zone.pk]))
        self.assertTrue(Zone.objects.exists())  # zone non vide
        self.chantier.apply_action('start')
        self.client.post(reverse('position_delete', args=[position.pk]))
        self.assertTrue(Position.objects.exists())
        self.chantier.status = 'preparation'
        self.chantier.save()
        self.client.post(reverse('position_delete', args=[position.pk]))
        self.client.post(reverse('zone_delete', args=[zone.pk]))
        self.assertFalse(Zone.objects.exists())

    def test_locked_chantier_is_read_only(self):
        zone = self._zone()
        Chantier.objects.filter(pk=self.chantier.pk).update(status='received')
        self._position(zone)
        self._zone()
        self.assertEqual((Zone.objects.count(), Position.objects.count()), (1, 0))
        self.assertEqual(self.client.get(reverse('zone_update', args=[zone.pk])).status_code, 302)

    def test_standard_texts(self):
        self.client.post(reverse('standard_text_list'), {'text': 'Trou à reboucher au mortier.'})
        text = StandardText.objects.get()
        zone = self._zone()
        page = self.client.get(reverse('chantier_detail', args=[self.chantier.pk]), {'tab': 'releve'})
        self.assertContains(page, 'Trou à reboucher au mortier.')
        self.client.post(reverse('standard_text_toggle', args=[text.pk]))
        text.refresh_from_db()
        self.assertFalse(text.is_active)
        self._position(zone)
        for url in (reverse('standard_text_list'), reverse('zone_update', args=[zone.pk]),
                    reverse('position_update', args=[Position.objects.get().pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
