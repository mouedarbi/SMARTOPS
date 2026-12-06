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
from .models import Chantier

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
