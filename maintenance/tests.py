"""
Fichier : tests.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Tests unitaires du modèle MaintenanceTicket et des contraintes d'intégrité temporelle.
"""

from django.test import TestCase, Client as HttpClient, override_settings
from django.urls import reverse
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from datetime import timedelta, date

from accounts.models import CustomUser
from inventory.models import Client, Building, EquipmentType, Equipment
from maintenance.models import Technician, MaintenanceTicket


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class MaintenanceTicketModelTestCase(TestCase):
    def setUp(self):
        self.user_tech = CustomUser.objects.create_user(
            username='tech_test',
            password='testpass123',
            role='technician'
        )
        self.tech_profile = self.user_tech.technician_profile

        self.client_obj = Client.objects.create(
            name='Test Client Corp',
            address='10 Rue du Test',
            contact_name='Alice Dupont',
            email='alice@testcorp.be'
        )
        self.building = Building.objects.create(
            client=self.client_obj,
            name='Bâtiment Principal',
            address='10 Rue du Test'
        )
        self.eq_type = EquipmentType.objects.create(name='Ascenseur')
        self.equipment = Equipment.objects.create(
            building=self.building,
            name='Ascenseur Nord',
            equipment_type=self.eq_type,
            serial_number='SN-ASC-001',
            installed_at=date(2025, 1, 15)
        )

    def test_ticket_creation_and_status_transitions(self):
        """Vérifie la création nominale et la transition des statuts d'un ticket."""
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment,
            type='maintenance',
            planned_start=now,
            planned_end=now + timedelta(hours=2),
        )
        self.assertEqual(ticket.status, 'pending')

        # Transition: planned, dès qu'un technicien est assigné
        ticket.technician = self.tech_profile
        ticket.save()
        self.assertEqual(ticket.status, 'planned')

        # Transition: in_progress avec horodatage de début
        ticket.status = 'in_progress'
        ticket.effective_start = now + timedelta(minutes=5)
        ticket.save()
        self.assertEqual(ticket.status, 'in_progress')

        # Transition: done avec rapport et horodatage de fin
        ticket.status = 'done'
        ticket.effective_end = now + timedelta(hours=1, minutes=30)
        ticket.intervention_report = "Intervention terminée avec succès."
        ticket.full_clean()
        ticket.save()
        self.assertEqual(ticket.status, 'done')

    def test_planned_end_before_planned_start_validation_and_constraint(self):
        """Vérifie que planned_end <= planned_start est rejeté par clean() et par la base de données."""
        now = timezone.now()
        ticket = MaintenanceTicket(
            equipment=self.equipment,
            technician=self.tech_profile,
            planned_start=now,
            planned_end=now - timedelta(minutes=30),
            status='planned'
        )

        # 1. Validation applicative via clean()
        with self.assertRaises(ValidationError):
            ticket.clean()

        # 2. Contrainte d'intégrité DB (CheckConstraint)
        with self.assertRaises(IntegrityError):
            MaintenanceTicket.objects.create(
                equipment=self.equipment,
                technician=self.tech_profile,
                planned_start=now,
                planned_end=now - timedelta(hours=1),
                status='planned'
            )

    def test_effective_end_before_effective_start_validation_and_constraint(self):
        """Vérifie que effective_end <= effective_start est rejeté par clean() et par la base de données."""
        now = timezone.now()
        ticket = MaintenanceTicket(
            equipment=self.equipment,
            technician=self.tech_profile,
            planned_start=now,
            planned_end=now + timedelta(hours=2),
            effective_start=now + timedelta(minutes=10),
            effective_end=now - timedelta(minutes=5),
            status='in_progress'
        )

        # 1. Validation applicative via clean()
        with self.assertRaises(ValidationError):
            ticket.clean()

        # 2. Contrainte d'intégrité DB (CheckConstraint)
        with self.assertRaises(IntegrityError):
            MaintenanceTicket.objects.create(
                equipment=self.equipment,
                technician=self.tech_profile,
                planned_start=now,
                planned_end=now + timedelta(hours=2),
                effective_start=now + timedelta(minutes=10),
                effective_end=now - timedelta(minutes=5),
                status='in_progress'
            )


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class MaintenanceWebViewsTestCase(TestCase):
    def setUp(self):
        self.manager = CustomUser.objects.create_user(
            username='manager_maint',
            password='Password123!',
            role='manager'
        )
        self.tech1_user = CustomUser.objects.create_user(
            username='tech_1',
            password='Password123!',
            role='technician'
        )
        self.tech1 = self.tech1_user.technician_profile

        self.tech2_user = CustomUser.objects.create_user(
            username='tech_2',
            password='Password123!',
            role='technician'
        )
        self.tech2 = self.tech2_user.technician_profile

        self.client_obj = Client.objects.create(name='Client Test SA', address='1 rue Test')
        self.building = Building.objects.create(client=self.client_obj, name='Batiment A', address='1 rue Test')
        self.eq_type = EquipmentType.objects.create(name='Pompe à chaleur')
        self.equipment = Equipment.objects.create(
            building=self.building,
            name='PAC 01',
            equipment_type=self.eq_type,
            serial_number='PAC-999',
            installed_at=date(2025, 2, 1)
        )
        self.http_client = HttpClient()
        self.http_client.login(username='manager_maint', password='Password123!')

    def test_ticket_form_builds_options_as_text(self):
        """Les noms de lieux reçus en JSON sont insérés comme texte (new Option), jamais comme HTML."""
        response = self.http_client.get(reverse('ticket_create'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('buildingSelect.add(new Option(b.name, b.id))', html)
        self.assertNotIn('${b.name}', html)

    def test_ticket_create_view_post_by_manager(self):
        """F5 : Test de création réelle d'un ticket par un gestionnaire via le formulaire Web."""
        url = reverse('ticket_create')
        data = {
            'client': self.client_obj.id,
            'building': self.building.id,
            'equipment': self.equipment.id,
            'technician': self.tech1.id,
            'type': 'maintenance',
            'status': 'done',  # ignoré : le statut est fixé par le système
            'planned_date': '2026-09-15',
            'start_time_slot': '10:00',
            'duration_seconds': 7200,
            'description': 'Maintenance préventive semestrielle.'
        }
        response = self.http_client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        # Vérification en base
        ticket = MaintenanceTicket.objects.filter(description__contains='Maintenance préventive semestrielle').first()
        self.assertIsNotNone(ticket)
        self.assertEqual(ticket.equipment, self.equipment)
        self.assertEqual(ticket.technician, self.tech1)
        self.assertEqual(ticket.status, 'planned')
        local_start = timezone.localtime(ticket.planned_start)
        local_end = timezone.localtime(ticket.planned_end)
        self.assertEqual(local_start.strftime('%Y-%m-%d %H:%M'), '2026-09-15 10:00')
        self.assertEqual(local_end.strftime('%Y-%m-%d %H:%M'), '2026-09-15 12:00')

    def test_ticket_update_view_reassign_technician_and_reschedule(self):
        """F6 : Test de réaffectation d'un technicien et replanification d'un ticket existant."""
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment,
            technician=self.tech1,
            type='repair',
            status='pending',
            planned_start=now,
            planned_end=now + timedelta(hours=1),
            description='Dépannage PAC'
        )

        # Ticket planifié : le changement de technicien passe par « Réassigner ».
        url = reverse('ticket_reassign', kwargs={'pk': ticket.id})
        data = {
            'client': self.client_obj.id,
            'building': self.building.id,
            'equipment': self.equipment.id,
            'technician': self.tech2.id,  # Réaffectation à tech2
            'type': 'repair',
            'status': 'planned',
            'planned_date': '2026-09-20',
            'start_time_slot': '14:00',
            'duration_seconds': 3600,
            'description': 'Dépannage PAC réaffecté.'
        }
        response = self.http_client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        ticket.refresh_from_db()
        self.assertEqual(ticket.technician, self.tech2)  # Nouveau technicien bien affecté
        self.assertEqual(ticket.status, 'planned')
        local_start = timezone.localtime(ticket.planned_start)
        self.assertEqual(local_start.strftime('%Y-%m-%d %H:%M'), '2026-09-20 14:00')

    def test_ticket_update_locked_when_in_progress(self):
        """Sécurité : Vérifie le verrouillage d'édition si l'intervention est en cours."""
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment,
            technician=self.tech1,
            type='repair',
            status='in_progress',
            planned_start=now,
            planned_end=now + timedelta(hours=1),
            effective_start=now,
            description='En cours'
        )
        url = reverse('ticket_update', kwargs={'pk': ticket.id})
        response = self.http_client.get(url, follow=True)
        self.assertRedirects(response, reverse('ticket_detail', kwargs={'pk': ticket.id}))


def _tiny_png(name='photo.png'):
    """Retourne un fichier PNG 1x1 valide pour les tests d'upload."""
    import io
    from django.core.files.uploadedfile import SimpleUploadedFile
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new('RGB', (1, 1), '#3b82f6').save(buf, format='PNG')
        content = buf.getvalue()
    except Exception:
        content = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
                   b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00'
                   b'\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82')
    return SimpleUploadedFile(name, content, content_type='image/png')


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    MEDIA_ROOT='/tmp/smartops_test_media',
)
class InterventionPhotoTestCase(TestCase):
    def setUp(self):
        from accounts.models import CustomUser
        self.manager = CustomUser.objects.create_user(username='mgr_photo', password='Password123!', role='manager')
        self.tech_user = CustomUser.objects.create_user(username='tech_photo', password='Password123!', role='technician')
        self.tech = self.tech_user.technician_profile
        self.client_obj = Client.objects.create(name='Client Photo', address='1 rue')
        self.building = Building.objects.create(client=self.client_obj, name='Bat P', address='1 rue')
        self.eq_type = EquipmentType.objects.create(name='Chaudière')
        self.equipment = Equipment.objects.create(
            building=self.building, name='CH 1', equipment_type=self.eq_type,
            serial_number='CH-1', installed_at=date(2025, 1, 1),
        )
        now = timezone.now()
        self.ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='maintenance',
            status='in_progress', planned_start=now, planned_end=now + timedelta(hours=2),
            effective_start=now,
        )

    def test_ticket_links_to_its_equipment_building_and_client(self):
        """La fiche ticket mène aux fiches de l'équipement (historique), du lieu et du client (issue #29)."""
        http = HttpClient()
        http.login(username='mgr_photo', password='Password123!')
        response = http.get(reverse('ticket_detail', kwargs={'pk': self.ticket.id}))
        self.assertContains(response, f'href="{reverse("equipment_detail", args=[self.equipment.pk])}"', count=1)
        self.assertContains(response, f'href="{reverse("building_detail", args=[self.building.pk])}"')
        self.assertContains(response, f'href="{reverse("client_detail", args=[self.client_obj.pk])}"')

    def test_export_pdf_button_prints_and_layout_has_print_stylesheet(self):
        """Le bouton « Exporter PDF » déclenche l'impression ; la mise en page masque menu et en-tête (issue #5)."""
        http = HttpClient()
        http.login(username='mgr_photo', password='Password123!')
        html = http.get(reverse('ticket_detail', kwargs={'pk': self.ticket.id})).content.decode()
        button = html[html.index('Exporter PDF') - 600:html.index('Exporter PDF')]
        self.assertIn('window.print()', button)
        self.assertIn('@media print', html)
        self.assertIn('app-sidebar', html)
        self.assertIn('no-print', html)

    def test_manager_can_upload_and_delete_photo(self):
        http = HttpClient()
        http.login(username='mgr_photo', password='Password123!')
        url = reverse('ticket_detail', kwargs={'pk': self.ticket.id})

        resp = http.post(url, {'action': 'add_photo', 'phase': 'after', 'caption': 'Test',
                               'image': _tiny_png()})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.ticket.photos.count(), 1)
        photo = self.ticket.photos.first()
        self.assertEqual(photo.phase, 'after')
        self.assertEqual(photo.uploaded_by, self.manager)

        resp = http.post(url, {'action': 'delete_photo', 'photo_id': photo.id})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.ticket.photos.count(), 0)

    def test_detail_timeline_reflects_lifecycle(self):
        """L'onglet Historique liste les évènements clés dérivés des horodatages."""
        self.ticket.effective_end = timezone.now() + timedelta(hours=1)
        self.ticket.status = 'done'
        self.ticket.save()

        http = HttpClient()
        http.login(username='mgr_photo', password='Password123!')
        resp = http.get(reverse('ticket_detail', kwargs={'pk': self.ticket.id}))
        self.assertEqual(resp.status_code, 200)
        timeline = resp.context['timeline']
        labels = [e['label'] for e in timeline]
        self.assertIn("Ticket créé", labels)
        self.assertIn("Démarrage terrain", labels)
        self.assertIn("Clôture terrain", labels)
        # Ordre chronologique
        self.assertEqual([e['at'] for e in timeline], sorted(e['at'] for e in timeline))

    def test_technician_uploads_photo_on_own_ticket(self):
        http = HttpClient()
        http.login(username='tech_photo', password='Password123!')
        url = reverse('technician_ticket_detail', kwargs={'pk': self.ticket.id})

        resp = http.post(url, {'action': 'add_photo', 'phase': 'during', 'image': _tiny_png()})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.ticket.photos.count(), 1)
        self.assertEqual(self.ticket.photos.first().uploaded_by, self.tech_user)

    def test_upload_rejects_non_image_files(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        tech = HttpClient()
        tech.login(username='tech_photo', password='Password123!')
        manager = HttpClient()
        manager.force_login(self.manager)
        for http, url_name in ((tech, 'technician_ticket_detail'), (manager, 'ticket_detail')):
            fake = SimpleUploadedFile('photo.jpg', b'not an image', content_type='image/jpeg')
            http.post(reverse(url_name, kwargs={'pk': self.ticket.id}),
                      {'action': 'add_photo', 'phase': 'during', 'image': fake})
        self.assertEqual(self.ticket.photos.count(), 0)

    def tearDown(self):
        import shutil
        shutil.rmtree('/tmp/smartops_test_media', ignore_errors=True)



@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class TicketListSectionsTestCase(TestCase):
    """Liste des interventions : onglets « Toutes les interventions » et « À planifier »."""

    def setUp(self):
        from maintenance.services import reschedule_ticket
        CustomUser.objects.create_user(username='chef', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_s', password='Password123!', role='technician').technician_profile
        client = Client.objects.create(name='Client S', address='1 rue S')
        building = Building.objects.create(client=client, name='Site S', address='1 rue S')
        self.equipment = Equipment.objects.create(
            building=building, name='Chaudière', equipment_type=EquipmentType.objects.create(name='Chaudière'),
            serial_number='CH-1', installed_at=date(2025, 1, 1),
        )
        # Heure fixée à 10:00 (heure locale) : le résultat ne dépend pas de l'heure du test.
        from unittest import mock
        now = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)
        patcher = mock.patch('django.utils.timezone.now', return_value=now)
        patcher.start()
        self.addCleanup(patcher.stop)
        today_noon = now.replace(hour=12)

        # Intervention clôturée « à replanifier » : crée une suite sans technicien.
        origin = self._ticket(now - timedelta(days=2), status='in_progress', technician=self.tech, effective_start=now - timedelta(days=2))
        self.follow_up = reschedule_ticket(origin, report='Pièce manquante.')
        self.origin = origin
        self.late = self._ticket(now - timedelta(days=1), status='planned', technician=self.tech)
        self.started_early = self._ticket(now + timedelta(days=1), status='in_progress', technician=self.tech, effective_start=now)
        self.today = self._ticket(today_noon, status='planned', technician=self.tech)
        self.future = self._ticket(now + timedelta(days=20), status='planned', technician=self.tech)
        self.unassigned = self._ticket(now + timedelta(days=5), status='pending')
        self.done = self._ticket(now - timedelta(days=3), status='done', technician=self.tech, effective_start=now - timedelta(days=3), effective_end=now - timedelta(days=3) + timedelta(hours=1))
        self.old_late = self._ticket(now - timedelta(days=10), status='planned', technician=self.tech)
        self.done_today = self._ticket(now - timedelta(hours=3), status='done', technician=self.tech,
                                       effective_start=now - timedelta(hours=2), effective_end=now - timedelta(hours=1))

        self.http = HttpClient()
        self.http.login(username='chef', password='Password123!')

    def _ticket(self, start, **kwargs):
        return MaintenanceTicket.objects.create(
            equipment=self.equipment, type='maintenance', planned_start=start, planned_end=start + timedelta(hours=1), **kwargs,
        )

    def _ids(self, rows):
        return [t.pk for t in rows]

    def test_ticket_list_is_translated(self):
        """Étape 4 de la traduction : onglets, motifs, filtres et tableau de la liste en FR / NL / EN."""
        manager = CustomUser.objects.get(username='chef')
        expected = {
            'fr': ('Liste des interventions', 'À planifier', "Suite de l'intervention", 'Équipement / Client'),
            'nl': ('Lijst van interventies', 'In te plannen', 'Vervolg van interventie', 'Toestel / Klant'),
            'en': ('Work order list', 'To schedule', 'Follow-up of work order', 'Equipment / Customer'),
        }
        for language, texts in expected.items():
            manager.language = language
            manager.save()
            response = self.http.get(reverse('ticket_list'), {'tab': 'a-planifier'})
            for text in texts:
                self.assertContains(response, text, msg_prefix=language)
        response = self.http.get(reverse('ticket_list'), {'tab': 'toutes'})
        self.assertContains(response, 'Filter')  # dernière langue active : anglais

    def test_ticket_detail_is_translated(self):
        """Étape 4 de la traduction : fiche d'intervention (onglets, chronologie) en FR / NL / EN."""
        manager = CustomUser.objects.get(username='chef')
        ticket = MaintenanceTicket.objects.filter(status='to_reschedule').first()
        expected = {
            'fr': ('Début Réel (Terrain)', 'Consignes & Description', 'Historique', 'Ticket créé', 'Ticket de suite'),
            'nl': ('Werkelijke start (terrein)', 'Instructies & beschrijving', 'Geschiedenis', 'Ticket aangemaakt', 'Vervolgticket'),
            'en': ('Actual start (on site)', 'Instructions & description', 'History', 'Ticket created', 'Follow-up ticket'),
        }
        for language, texts in expected.items():
            manager.language = language
            manager.save()
            response = self.http.get(reverse('ticket_detail', args=[ticket.pk]))
            for text in texts:
                self.assertContains(response, text, msg_prefix=language)

    def test_ticket_form_is_translated(self):
        """Étape 4 de la traduction : formulaire de création (libellés, durées, titre) en FR / NL / EN."""
        manager = CustomUser.objects.get(username='chef')
        expected = {
            'fr': ('Nouveau ticket d&#x27;intervention', 'Sélection Rapide', '1 heure', 'Ajouter le ticket'),
            'nl': ('Nieuw interventieticket', 'Snelle selectie', '1 uur', 'Ticket toevoegen'),
            'en': ('New work order ticket', 'Quick selection', '1 hour', 'Add the ticket'),
        }
        for language, texts in expected.items():
            manager.language = language
            manager.save()
            response = self.http.get(reverse('ticket_create'))
            for text in texts:
                self.assertContains(response, text, msg_prefix=language)

    def test_ticket_cancel_is_translated(self):
        """Étape 4 de la traduction : page d'annulation en FR / NL / EN."""
        manager = CustomUser.objects.get(username='chef')
        ticket = MaintenanceTicket.objects.filter(status__in=('pending', 'planned')).first()
        expected = {'nl': ('Annulering #', 'Reden van de annulering'), 'en': ('Cancellation #', 'Reason for cancellation')}
        for language, texts in expected.items():
            manager.language = language
            manager.save()
            response = self.http.get(reverse('ticket_cancel', args=[ticket.pk]))
            for text in texts:
                self.assertContains(response, text, msg_prefix=language)

    def test_to_plan_tab(self):
        """Onglet « À planifier » : sans technicien (suites comprises) et planifiées en retard de moins de 7 jours."""
        # Tri par date prévue croissante : ordre de la file indépendant de l'ordre de création.
        response = self.http.get(reverse('ticket_list'), {'tab': 'a-planifier', 'sort': 'planned_start', 'order': 'asc'})
        ctx = response.context
        self.assertEqual(ctx['tab'], 'a-planifier')
        self.assertEqual(self._ids(ctx['tickets']), [self.follow_up.pk, self.late.pk, self.unassigned.pk])
        self.assertEqual([t.plan_reason for t in ctx['tickets']], ['follow_up', 'late', 'unassigned'])
        self.assertEqual(ctx['tickets'][0].origin_id, self.origin.pk)
        self.assertEqual(ctx['to_plan_count'], 3)
        self.assertEqual(ctx['older_late'], 1)
        html = response.content.decode()
        self.assertIn(f"Suite de l'intervention #{self.origin.pk}", html)
        self.assertIn('Créneau dépassé, non démarrée', html)
        self.assertIn('Non attribué', html)
        self.assertIn('name="technician"', html)  # filtres dans chaque onglet

    def test_tabs_list_last_created_first_and_filter(self):
        """Chaque onglet : dernier ticket créé en premier par défaut, et les filtres s'appliquent à l'onglet."""
        response = self.http.get(reverse('ticket_list'), {'tab': 'a-planifier'})
        self.assertEqual(self._ids(response.context['tickets']), [self.unassigned.pk, self.late.pk, self.follow_up.pk])
        response = self.http.get(reverse('ticket_list'), {'tab': 'a-planifier', 'technician': 'none'})
        self.assertEqual(self._ids(response.context['tickets']), [self.unassigned.pk, self.follow_up.pk])
        self.assertEqual(response.context['tab'], 'a-planifier')
        self.assertEqual(response.context['to_plan_count'], 3)  # compteur sans filtre
        response = self.http.get(reverse('ticket_list'), {'tab': 'en-cours', 'technician': 'none'})
        self.assertEqual(self._ids(response.context['tickets']), [])
        self.assertEqual(response.context['in_progress_count'], 1)

    def test_general_tab_lists_everything_with_filters(self):
        """Onglet « Toutes les interventions » : toutes les interventions et le moteur de filtres ; plus de tableau du jour."""
        self.assertEqual(self.http.get(reverse('ticket_list')).context['tab'], 'a-planifier')  # onglet par défaut
        response = self.http.get(reverse('ticket_list'), {'tab': 'toutes'})
        self.assertEqual(response.context['tab'], 'toutes')
        self.assertEqual(response.context['to_plan_count'], 3)  # compteur de l'onglet
        rest = self._ids(response.context['tickets'])
        for ticket in (self.follow_up, self.late, self.started_early, self.today, self.future,
                       self.unassigned, self.done, self.origin, self.old_late, self.done_today):
            self.assertIn(ticket.pk, rest)
        html = response.content.decode()
        self.assertIn('name="technician"', html)
        self.assertNotIn('Interventions du jour', html)

    def test_in_progress_tab(self):
        """Onglet « En cours » : interventions démarrées non clôturées, quelle que soit leur date, avec filtres."""
        response = self.http.get(reverse('ticket_list'), {'tab': 'en-cours'})
        self.assertEqual(self._ids(response.context['tickets']), [self.started_early.pk])
        self.assertIn('name="technician"', response.content.decode())

    def test_filtered_link_without_tab_opens_the_full_list(self):
        self.assertEqual(self.http.get(reverse('ticket_list'), {'technician': 'none'}).context['tab'], 'toutes')

    def test_assigned_ticket_leaves_the_to_plan_tab(self):
        self.follow_up.technician = self.tech
        self.follow_up.planned_start = timezone.now() + timedelta(days=2)
        self.follow_up.planned_end = self.follow_up.planned_start + timedelta(hours=1)
        self.follow_up.save()
        response = self.http.get(reverse('ticket_list'), {'tab': 'a-planifier'})
        self.assertEqual(self._ids(response.context['tickets']), [self.unassigned.pk, self.late.pk])

    def test_filters_show_a_single_result_list(self):
        response = self.http.get(reverse('ticket_list'), {'status': 'in_progress'})
        self.assertTrue(response.context['filtering'])
        self.assertEqual(self._ids(response.context['tickets']), [self.started_early.pk])

    def test_unassigned_filter(self):
        response = self.http.get(reverse('ticket_list'), {'technician': 'none'})
        self.assertEqual(set(self._ids(response.context['tickets'])), {self.follow_up.pk, self.unassigned.pk})

    def test_date_filter_uses_local_day(self):
        """Filtre par date en heure locale, sans recherche __date (inopérante sur MySQL sans fuseaux)."""
        day = timezone.localdate(self.today.planned_start).isoformat()
        response = self.http.get(reverse('ticket_list'), {'date': day})
        self.assertIn(self.today.pk, self._ids(response.context['tickets']))
        self.assertNotIn(self.future.pk, self._ids(response.context['tickets']))

    def test_invalid_date_filter_is_ignored(self):
        response = self.http.get(reverse('ticket_list'), {'date': 'pas-une-date'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['filtering'])


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class ScheduleConflictTestCase(TestCase):
    """Un technicien ne peut pas avoir deux interventions sur des créneaux qui se chevauchent."""

    def setUp(self):
        from rest_framework.test import APIClient
        self.manager = CustomUser.objects.create_user(username='chef_c', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_c', password='Password123!', role='technician').technician_profile
        self.other_tech = CustomUser.objects.create_user(username='tech_d', password='Password123!', role='technician').technician_profile
        self.client_obj = Client.objects.create(name='Client C', address='1 rue C')
        self.building = Building.objects.create(client=self.client_obj, name='Site C', address='1 rue C')
        self.equipment = Equipment.objects.create(
            building=self.building, name='Pompe', equipment_type=EquipmentType.objects.create(name='Pompe'),
            serial_number='PO-1', installed_at=date(2025, 1, 1),
        )
        # Intervention existante : 15/12/2026 de 09:00 à 10:30 (heure locale).
        self.start = timezone.make_aware(timezone.datetime(2026, 12, 15, 9, 0))
        self.existing = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='maintenance', status='planned',
            planned_start=self.start, planned_end=self.start + timedelta(minutes=90),
        )
        self.http = HttpClient()
        self.http.login(username='chef_c', password='Password123!')
        self.api = APIClient()
        self.api.force_authenticate(self.manager)

    def _form_data(self, **overrides):
        data = {
            'client': self.client_obj.id, 'building': self.building.id, 'equipment': self.equipment.id,
            'technician': self.tech.id, 'type': 'maintenance', 'status': 'planned',
            'planned_date': '2026-12-15', 'start_time_slot': '10:00', 'duration_seconds': 3600,
            'description': 'Contrôle',
        }
        data.update(overrides)
        return data

    def _unassigned_ticket(self):
        """Ticket « En attente » (créé sans technicien), à assigner par le formulaire de modification."""
        return MaintenanceTicket.objects.create(
            equipment=self.equipment, type='maintenance',
            planned_start=self.start.replace(hour=16), planned_end=self.start.replace(hour=17),
        )

    def test_form_refuses_overlapping_slot(self):
        ticket = self._unassigned_ticket()
        response = self.http.post(reverse('ticket_update', args=[ticket.pk]), self._form_data())
        self.assertEqual(response.status_code, 200)
        ticket.refresh_from_db()
        self.assertIsNone(ticket.technician)
        html = response.content.decode()
        self.assertIn('Conflit de planning', html)
        self.assertIn(f'#{self.existing.pk}', html)
        self.assertIn(reverse('ticket_detail', args=[self.existing.pk]), html)
        self.assertIn('le 15/12 de 09:00 à 10:30', html)

    def test_conflict_message_is_translated(self):
        """Messages système : le conflit de planning suit la langue du gestionnaire."""
        manager = CustomUser.objects.get(username='chef_c')
        manager.language = 'en'
        manager.save()
        ticket = self._unassigned_ticket()
        html = self.http.post(reverse('ticket_update', args=[ticket.pk]), self._form_data()).content.decode()
        self.assertIn('Scheduling conflict', html)
        self.assertIn('is already assigned to work order', html)
        self.assertIn(f'#{self.existing.pk}', html)
        self.assertIn('on 15/12 from 09:00 to 10:30', html)
        manager.language = 'nl'
        manager.save()
        html = self.http.post(reverse('ticket_update', args=[ticket.pk]), self._form_data()).content.decode()
        self.assertIn('Planningsconflict', html)

    def test_form_accepts_adjacent_slot_other_technician_or_unassigned(self):
        for data in (
            self._form_data(start_time_slot='10:30'),
            self._form_data(technician=self.other_tech.id),
            self._form_data(technician=''),
        ):
            ticket = self._unassigned_ticket()
            response = self.http.post(reverse('ticket_update', args=[ticket.pk]), data)
            self.assertEqual(response.status_code, 302, data)
        self.assertEqual(MaintenanceTicket.objects.count(), 4)

    def test_finished_canceled_or_rescheduled_tickets_do_not_block(self):
        for status in ('done', 'canceled', 'to_reschedule'):
            self.existing.status = status
            self.existing.save()
            self.assertIsNone(self._conflict(self.start, self.start + timedelta(hours=1)), status)

    def test_started_ticket_occupies_its_effective_slot(self):
        """Démarrée à 14:00 pour 1h30 : le créneau prévu de 09:00 est libéré, 14:00–15:30 est occupé."""
        self.existing.status = 'in_progress'
        self.existing.effective_start = self.start.replace(hour=14)
        self.existing.save()
        self.assertIsNone(self._conflict(self.start, self.start + timedelta(hours=1)))
        conflict = self._conflict(self.start.replace(hour=15), self.start.replace(hour=16))
        self.assertEqual(conflict, self.existing)
        self.assertEqual(timezone.localtime(conflict.busy_end).strftime('%H:%M'), '15:30')

    def test_editing_a_ticket_does_not_conflict_with_itself(self):
        response = self.http.post(reverse('ticket_update', args=[self.existing.pk]), self._form_data(start_time_slot='09:00', duration_seconds=5400))
        self.assertEqual(response.status_code, 302)

    def test_moving_a_ticket_onto_another_is_refused(self):
        other = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='maintenance', status='planned',
            planned_start=self.start.replace(hour=14), planned_end=self.start.replace(hour=15),
        )
        response = self.http.post(reverse('ticket_reassign', args=[other.pk]), self._form_data(start_time_slot='09:30'))
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db()
        self.assertEqual(timezone.localtime(other.planned_start).hour, 14)

    def test_api_refuses_overlapping_slot(self):
        payload = {
            'equipment': self.equipment.id, 'type': 'repair',
            'planned_start': self.start.replace(hour=10).isoformat(), 'planned_end': self.start.replace(hour=11).isoformat(),
        }
        created = self.api.post('/api/v1/tickets/', payload, format='json')
        self.assertEqual(created.status_code, 201)
        url = f"/api/v1/tickets/{created.data['id']}/"
        response = self.api.patch(url, {'technician': self.tech.id}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Conflit de planning', str(response.data['planned_start']))
        response = self.api.patch(url, {
            'technician': self.tech.id,
            'planned_start': self.start.replace(hour=11).isoformat(), 'planned_end': self.start.replace(hour=12).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'planned')

    def test_emergency_may_overlap_with_a_warning(self):
        """Une urgence peut chevaucher le planning du technicien : enregistrée, avec un avertissement."""
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, type='emergency',
            planned_start=self.start.replace(hour=16), planned_end=self.start.replace(hour=17),
        )
        response = self.http.post(reverse('ticket_update', args=[ticket.pk]), self._form_data(type='emergency'), follow=True)
        ticket.refresh_from_db()
        self.assertEqual((ticket.technician, ticket.status), (self.tech, 'planned'))
        self.assertContains(response, 'Urgence placée en chevauchement')
        created = self.api.post('/api/v1/tickets/', {
            'equipment': self.equipment.id, 'type': 'emergency',
            'planned_start': self.start.replace(hour=9, minute=30).isoformat(),
            'planned_end': self.start.replace(hour=10, minute=30).isoformat(),
        }, format='json')
        response = self.api.patch(f"/api/v1/tickets/{created.data['id']}/", {'technician': self.tech.id}, format='json')
        self.assertEqual(response.status_code, 200)

    def test_api_patch_onto_another_slot_is_refused(self):
        other = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='maintenance', status='planned',
            planned_start=self.start.replace(hour=14), planned_end=self.start.replace(hour=15),
        )
        response = self.api.patch(f'/api/v1/tickets/{other.pk}/', {
            'planned_start': self.start.replace(hour=9, minute=30).isoformat(),
            'planned_end': self.start.replace(hour=10, minute=30).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def _conflict(self, start, end):
        from maintenance.services import find_schedule_conflict
        return find_schedule_conflict(self.tech, start, end)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TicketFormLocalTimeTestCase(TestCase):
    """Le formulaire de modification affiche l'heure locale : l'enregistrer sans changement ne décale rien."""

    def test_edit_form_shows_local_time_and_keeps_the_slot(self):
        from maintenance.forms import MaintenanceTicketForm
        CustomUser.objects.create_user(username='chef_t', password='Password123!', role='manager')
        tech = CustomUser.objects.create_user(username='tech_t', password='Password123!', role='technician').technician_profile
        client_obj = Client.objects.create(name='Client T', address='1 rue T')
        building = Building.objects.create(client=client_obj, name='Site T', address='1 rue T')
        equipment = Equipment.objects.create(
            building=building, name='Clim', equipment_type=EquipmentType.objects.create(name='Clim'),
            serial_number='CL-1', installed_at=date(2025, 1, 1),
        )
        # 09:00 heure de Paris en été = 07:00 UTC : l'ancien formulaire affichait 07:00 et réenregistrait 07:00 heure locale.
        start = timezone.make_aware(timezone.datetime(2026, 7, 10, 9, 0))
        ticket = MaintenanceTicket.objects.create(
            equipment=equipment, technician=tech, type='maintenance', status='planned',
            planned_start=start, planned_end=start + timedelta(minutes=90),
        )
        # Relu depuis la base (heure UTC), comme dans la vue de modification.
        form = MaintenanceTicketForm(instance=MaintenanceTicket.objects.get(pk=ticket.pk))
        self.assertEqual(form.fields['planned_date'].initial, '2026-07-10')
        self.assertEqual(form.fields['start_time_slot'].initial, '09:00')

        http = HttpClient()
        http.login(username='chef_t', password='Password123!')
        response = http.post(reverse('ticket_update', args=[ticket.pk]), {
            'client': client_obj.id, 'building': building.id, 'equipment': equipment.id, 'technician': tech.id,
            'type': 'maintenance', 'status': 'planned', 'planned_date': form.fields['planned_date'].initial,
            'start_time_slot': form.fields['start_time_slot'].initial, 'duration_seconds': 5400, 'description': 'Contrôle annuel.',
        })
        self.assertEqual(response.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.planned_start, start)


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TechnicianCalendarTestCase(TestCase):
    """Chaque technicien a son calendrier django-scheduler ; les événements de ses tickets y sont rangés."""

    def setUp(self):
        from schedule.models import Calendar
        self.Calendar = Calendar
        self.manager = CustomUser.objects.create_user(username='chef_cal', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(
            username='tech_cal', password='Password123!', role='technician', first_name='Jean', last_name='Dupont',
        ).technician_profile
        self.other_tech = CustomUser.objects.create_user(
            username='tech_cal2', password='Password123!', role='technician', first_name='Jean', last_name='Dupont',
        ).technician_profile
        client_obj = Client.objects.create(name='Client Cal', address='1 rue Cal')
        building = Building.objects.create(client=client_obj, name='Site Cal', address='1 rue Cal')
        self.equipment = Equipment.objects.create(
            building=building, name='Chaudière', equipment_type=EquipmentType.objects.create(name='Chaudière'),
            serial_number='CH-1', installed_at=date(2025, 1, 1),
        )
        self.start = timezone.make_aware(timezone.datetime(2026, 12, 15, 9, 0))

    def _ticket(self, technician, **extra):
        return MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=technician, type='repair', status='planned',
            planned_start=self.start, planned_end=self.start + timedelta(hours=1), **extra,
        )

    def test_new_technician_gets_own_calendar(self):
        """Un nouveau technicien reçoit son calendrier ; deux homonymes ont des slugs différents."""
        from maintenance.calendars import OWNER, get_technician_calendar
        calendar = self.Calendar.objects.get_calendar_for_object(self.tech, distinction=OWNER)
        other = self.Calendar.objects.get_calendar_for_object(self.other_tech, distinction=OWNER)
        self.assertNotEqual(calendar.slug, other.slug)
        self.assertEqual(get_technician_calendar(self.tech), calendar)

    def _events(self, ticket):
        """Événement global et copies du ticket."""
        from maintenance.calendars import assignment_events
        ticket.refresh_from_db()
        return ticket.event, list(assignment_events(ticket))

    def test_assignment_copies_event(self):
        """Assigner : l'événement reste dans le global (créneau prévu) et une copie va chez le technicien."""
        from maintenance.calendars import GLOBAL_CALENDAR_SLUG, get_technician_calendar
        from schedule.models import EventRelation
        ticket = self._ticket(self.tech)
        event, copies = self._events(ticket)
        self.assertEqual(event.calendar.slug, GLOBAL_CALENDAR_SLUG)
        self.assertEqual(list(EventRelation.objects.get_events_for_object(ticket, 'ticket', inherit=False)), [event])
        self.assertEqual([c.calendar for c in copies], [get_technician_calendar(self.tech)])

    def test_unassign_then_reassign(self):
        """Retirer le technicien supprime sa copie et ramène le ticket à l'état non assigné ; réassigner recrée une copie."""
        from maintenance.calendars import GLOBAL_CALENDAR_SLUG, get_technician_calendar
        from schedule.models import Event
        ticket = self._ticket(self.tech)
        global_event, _ = self._events(ticket)

        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        response = http.post(reverse('ticket_reassign', args=[ticket.pk]), {
            'client': self.equipment.building.client_id, 'building': self.equipment.building_id,
            'equipment': self.equipment.pk, 'technician': '', 'type': 'repair', 'status': 'planned',
            'planned_date': '2026-12-15', 'start_time_slot': '09:00', 'duration_seconds': 3600, 'description': '',
        })
        self.assertEqual(response.status_code, 302)
        event, copies = self._events(ticket)
        self.assertIsNone(ticket.technician)
        self.assertEqual(copies, [])
        self.assertEqual(event.pk, global_event.pk)
        self.assertEqual(event.calendar.slug, GLOBAL_CALENDAR_SLUG)
        self.assertEqual(Event.objects.count(), 1)
        api = http.get(reverse('api_events'), {'technician': self.tech.pk}).json()
        self.assertEqual(api, [])
        self.assertEqual([e['id'] for e in http.get(reverse('api_events')).json()], [ticket.pk])

        ticket.technician = self.other_tech
        ticket.save()
        event, copies = self._events(ticket)
        self.assertEqual(event.pk, global_event.pk)
        self.assertEqual([c.calendar for c in copies], [get_technician_calendar(self.other_tech)])

    def test_direct_reassign_moves_copy_only(self):
        """Réassigner directement : la copie change de calendrier, l'événement global ne bouge pas."""
        from maintenance.calendars import get_technician_calendar
        ticket = self._ticket(self.tech)
        global_event, _ = self._events(ticket)
        ticket.technician = self.other_tech
        ticket.save()
        event, copies = self._events(ticket)
        self.assertEqual(event.pk, global_event.pk)
        self.assertEqual([c.calendar for c in copies], [get_technician_calendar(self.other_tech)])

    def test_saving_twice_keeps_single_event(self):
        """Réenregistrer l'instance qui vient d'être créée ne crée ni second événement ni seconde copie."""
        from schedule.models import Event
        ticket = self._ticket(self.tech)
        ticket.description = 'Fuite'
        ticket.save()
        self.assertEqual(Event.objects.count(), 2)

    def test_copy_carries_real_hours(self):
        """Le global garde le créneau prévu ; la copie suit le réel (démarré en retard, fin = début réel + durée prévue)."""
        ticket = self._ticket(self.tech)
        ticket.status = 'in_progress'
        ticket.effective_start = self.start + timedelta(minutes=90)
        ticket.save()
        event, copies = self._events(ticket)
        self.assertEqual((event.start, event.end), (ticket.planned_start, ticket.planned_end))
        self.assertEqual(copies[0].start, ticket.effective_start)
        self.assertEqual(copies[0].end, ticket.effective_start + timedelta(hours=1))

    def test_ticket_deletion_removes_both_events(self):
        """Supprimer un ticket supprime l'événement global et la copie."""
        from schedule.models import Event
        self._ticket(self.tech).delete()
        self.assertEqual(Event.objects.count(), 0)

    def test_removed_technician_loses_copies_only(self):
        """
        Un technicien qui a des interventions ne peut pas être supprimé (historique). Sans intervention,
        il perd son calendrier ; l'événement global du ticket qu'il avait reste pour une réassignation.
        """
        from django.db.models import ProtectedError
        from maintenance.calendars import GLOBAL_CALENDAR_SLUG
        from schedule.models import Event
        ticket = self._ticket(self.tech)
        slug = self.Calendar.objects.get_calendar_for_object(self.tech, distinction='owner').slug
        with self.assertRaises(ProtectedError):
            self.tech.delete()
        self.assertTrue(self.Calendar.objects.filter(slug=slug).exists())

        ticket.technician = None
        ticket.save()
        self.tech.delete()
        event, copies = self._events(ticket)
        self.assertIsNone(ticket.technician)
        self.assertEqual(copies, [])
        self.assertEqual(event.calendar.slug, GLOBAL_CALENDAR_SLUG)
        self.assertEqual(Event.objects.count(), 1)
        self.assertFalse(self.Calendar.objects.filter(slug=slug).exists())

    def test_data_migration_backfills_and_is_idempotent(self):
        """La migration crée les calendriers manquants et les copies, sans toucher au global ni dupliquer."""
        import importlib
        from django.apps import apps
        from schedule.models import Event, EventRelation
        from maintenance.calendars import GLOBAL_CALENDAR_SLUG, get_global_calendar, get_technician_calendar
        migration = importlib.import_module('maintenance.migrations.0004_technician_calendars')
        ticket = self._ticket(self.tech)
        orphan = self._ticket(None)
        # État d'avant : un événement par ticket dans le global, ni calendrier technicien, ni relation, ni copie.
        self.Calendar.objects.exclude(slug=GLOBAL_CALENDAR_SLUG).delete()
        EventRelation.objects.all().delete()
        self.assertEqual(Event.objects.count(), 2)

        migration.create_technician_calendars(apps, None)
        migration.create_technician_calendars(apps, None)

        event, copies = self._events(ticket)
        self.assertEqual(event.calendar, get_global_calendar())
        self.assertEqual([c.calendar for c in copies], [get_technician_calendar(self.tech)])
        orphan_event, orphan_copies = self._events(orphan)
        self.assertEqual(orphan_event.calendar, get_global_calendar())
        self.assertEqual(orphan_copies, [])
        self.assertEqual(Event.objects.count(), 3)
        self.assertEqual(self.Calendar.objects.count(), 3)

    def test_api_events_filters_by_technician_and_range(self):
        """Le planning d'un technicien ne montre que ses tickets, sur la période demandée."""
        mine = self._ticket(self.tech)
        self._ticket(self.other_tech)
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        url = reverse('api_events')
        self.assertEqual(len(http.get(url).json()), 2)
        data = http.get(url, {'technician': self.tech.pk}).json()
        self.assertEqual([e['id'] for e in data], [mine.pk])
        outside = http.get(url, {'technician': self.tech.pk, 'start': '2027-01-04T00:00:00+01:00', 'end': '2027-01-11T00:00:00+01:00'})
        self.assertEqual(outside.json(), [])
        inside = http.get(url, {'start': '2026-12-14', 'end': '2026-12-21'})
        self.assertEqual(len(inside.json()), 2)

    def test_api_events_tile_shows_client_then_equipment(self):
        """Tuile : société cliente puis appareil ; le statut passe par la classe (lampe), pas le texte."""
        ticket = self._ticket(self.tech)
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        event = http.get(reverse('api_events'), {'technician': self.tech.pk}).json()[0]
        equipment = ticket.equipment
        self.assertEqual(event['title'], f"{equipment.building.client.name} · {equipment.name}")
        self.assertNotIn('[', event['title'])
        self.assertIn(f'smo-status-{ticket.status}', event['classNames'])

    def test_planning_page_is_translated(self):
        """Étape 3 de la traduction : planning, légende et langue de FullCalendar en FR / NL / EN."""
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        expected = {
            'fr': ('Calendrier des Interventions', 'Nouvelle intervention', 'Par technicien', 'Tous les techniciens',
                   'Dépannage / Réparation', "SMO_CALENDAR_LOCALE = 'fr'"),
            'nl': ('Interventiekalender', 'Nieuwe interventie', 'Per technicus', 'Alle technici',
                   'Panne / Herstelling', "SMO_CALENDAR_LOCALE = 'nl'"),
            'en': ('Work order calendar', 'New work order', 'By technician', 'All technicians',
                   'Breakdown / Repair', "SMO_CALENDAR_LOCALE = 'en-gb'"),
        }
        for language, texts in expected.items():
            self.manager.language = language
            self.manager.save()
            response = http.get(reverse('maintenance_calendar'))
            for text in texts:
                self.assertContains(response, text, msg_prefix=language)

    def test_planning_all_technicians_tab(self):
        """Onglet « Tous les techniciens » : une ligne par technicien, événements de tous les techniciens."""
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        response = http.get(reverse('maintenance_calendar') + '?vue=tous')
        self.assertEqual(response.context['view_mode'], 'tous')
        ids = [t.pk for t in Technician.objects.all()]
        self.assertEqual(sorted(r['id'] for r in response.context['resources']), sorted(ids))
        self.assertContains(response, 'SmoResources.create')
        self.assertIn('?technicians=', response.context['events_url'])
        self.assertNotContains(response, 'id="technician-filter"')
        # Onglet par défaut : un technicien à la fois, avec le choix du technicien.
        response = http.get(reverse('maintenance_calendar'))
        self.assertEqual(response.context['view_mode'], 'technicien')
        self.assertContains(response, 'id="technician-filter"')

    def test_technician_pages_are_translated(self):
        """Étape 5 de la traduction : équipe technique et fiche technicien en FR / NL / EN."""
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        technician = Technician.objects.first()
        expected = {
            'fr': ('Équipe technique', 'Spécialités', 'Taux de succès'),
            'nl': ('Technisch team', 'Specialisaties', 'Slaagpercentage'),
            'en': ('Technical team', 'Specialties', 'Success rate'),
        }
        for language, (title, column, stat) in expected.items():
            self.manager.language = language
            self.manager.save()
            response = http.get(reverse('technician_list'))
            self.assertContains(response, title, msg_prefix=language)
            self.assertContains(response, column, msg_prefix=language)
            response = http.get(reverse('technician_detail', args=[technician.pk]), {'tab': 'statistiques'})
            self.assertContains(response, stat, msg_prefix=language)

    def test_planning_pages_render(self):
        """Le planning filtré et la fiche technicien affichent le calendrier du technicien."""
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        expected = f"{reverse('api_events')}?technician={self.tech.pk}"
        response = http.get(reverse('maintenance_calendar'), {'technician': self.tech.pk})
        self.assertEqual(response.context['events_url'], expected)
        self.assertEqual(response.context['selected_technician'], self.tech)
        response = http.get(reverse('technician_detail', args=[self.tech.pk]))
        self.assertContains(response, 'technician-planning')
        self.assertEqual(response.context['events_url'], expected)

    def test_planning_shows_one_technician_at_a_time(self):
        """Onglet par défaut du Planning : un technicien à la fois (la vue de tous est dans son propre onglet)."""
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        response = http.get(reverse('maintenance_calendar'))
        self.assertIsNotNone(response.context['selected_technician'])
        self.assertIn('?technician=', response.context['events_url'])
        self.assertEqual(response.context['view_mode'], 'technicien')

    def test_technician_api_reads_calendar(self):
        """L'API technicien lit son calendrier et expose son slug."""
        from rest_framework.test import APIClient
        from maintenance.calendars import get_technician_calendar
        now = timezone.now()
        MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='repair', status='planned',
            planned_start=now, planned_end=now + timedelta(hours=1),
        )
        api = APIClient()
        api.force_authenticate(self.tech.user)
        self.assertEqual(len(api.get(reverse('api_my_interventions')).json()), 1)
        self.assertEqual(api.get(reverse('api_me')).json()['calendar_slug'], get_technician_calendar(self.tech).slug)


    def test_technician_page_tabs(self):
        """Fiche technicien en onglets : planning par défaut, interventions, statistiques, profil."""
        ticket = self._ticket(self.tech)
        url = reverse('technician_detail', args=[self.tech.pk])
        self.assertContains(self.http_manager().get(url), 'technician-planning')
        http = self.http_manager()
        response = http.get(url, {'tab': 'interventions'})
        self.assertEqual([t.pk for t in response.context['interventions']], [ticket.pk])
        self.assertNotContains(response, 'technician-planning')
        self.assertContains(http.get(url, {'tab': 'statistiques'}), 'Taux de succès')
        self.assertContains(http.get(url, {'tab': 'profil'}), 'specialties_str')
        response = http.post(f"{url}?tab=profil", {'specialties_str': 'Froid, Gaz', 'is_active': 'on'})
        self.assertRedirects(response, f"{url}?tab=profil")
        self.tech.refresh_from_db()
        self.assertEqual(self.tech.specialties, ['Froid', 'Gaz'])

    def http_manager(self):
        http = HttpClient()
        http.login(username='chef_cal', password='Password123!')
        return http

    def test_closed_to_reschedule_is_shown_closed(self):
        """Clôturée « à replanifier » : bandeau orange « travail non effectué » avec le ticket de suite, couleurs distinctes au planning."""
        from maintenance.services import reschedule_ticket
        ticket = self._ticket(self.tech)
        ticket.status, ticket.effective_start = 'in_progress', timezone.now() - timedelta(minutes=5)
        ticket.save()
        follow_up = reschedule_ticket(ticket, report='Pièce manquante')
        response = self.http_manager().get(reverse('ticket_detail', args=[ticket.pk]))
        self.assertContains(response, 'Clôturée : travail non effectué, à replanifier')
        self.assertNotContains(response, 'Travail en cours')
        self.assertContains(response, reverse('ticket_detail', args=[follow_up.pk]))
        classes = {e['id']: e['classNames'] for e in self.http_manager().get(reverse('api_events')).json()}
        self.assertIn('smo-status-to_reschedule', classes[ticket.pk])
        self.assertIn('smo-status-pending', classes[follow_up.pk])

    def test_ticket_links_to_technician_page(self):
        """Depuis la fiche d'un ticket, le nom du technicien ouvre sa fiche (onglet Planning)."""
        ticket = self._ticket(self.tech)
        response = self.http_manager().get(reverse('ticket_detail', args=[ticket.pk]))
        self.assertContains(response, f'href="{reverse("technician_detail", args=[self.tech.pk])}"')

@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TicketStatusRuleTestCase(TestCase):
    """« En attente » / « Planifié » sont fixés par le système selon le technicien ; la gestion ne choisit pas le statut."""

    def setUp(self):
        from rest_framework.test import APIClient
        self.manager = CustomUser.objects.create_user(username='chef_st', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_st', password='Password123!', role='technician').technician_profile
        self.client_obj = Client.objects.create(name='Client St', address='1 rue St')
        self.building = Building.objects.create(client=self.client_obj, name='Site St', address='1 rue St')
        self.equipment = Equipment.objects.create(
            building=self.building, name='Ventilo', equipment_type=EquipmentType.objects.create(name='Ventilo'),
            serial_number='VE-1', installed_at=date(2025, 1, 1),
        )
        self.start = timezone.make_aware(timezone.datetime(2026, 12, 16, 9, 0))
        self.http = HttpClient()
        self.http.login(username='chef_st', password='Password123!')
        self.api = APIClient()
        self.api.force_authenticate(self.manager)

    def _ticket(self, **extra):
        return MaintenanceTicket.objects.create(
            equipment=self.equipment, type='repair',
            planned_start=self.start, planned_end=self.start + timedelta(hours=1), **extra,
        )

    def _update_data(self, **overrides):
        data = {
            'client': self.client_obj.id, 'building': self.building.id, 'equipment': self.equipment.id,
            'type': 'repair', 'planned_date': '2026-12-16', 'start_time_slot': '09:00', 'duration_seconds': 3600,
            'description': 'Contrôle annuel.',
        }
        data.update(overrides)
        return data

    def test_create_form_has_no_status_but_optional_technician(self):
        """Écran de création : pas de liste de statuts ; technicien facultatif ; le statut affiché est « En attente »."""
        response = self.http.get(reverse('ticket_create'))
        form = response.context['form']
        self.assertNotIn('status', form.fields)
        self.assertFalse(form.fields['technician'].required)
        self.assertContains(response, 'En attente')

    def test_create_with_and_without_technician(self):
        """Créé avec un technicien : « Planifié » ; sans : « En attente »."""
        self.http.post(reverse('ticket_create'), self._update_data(technician=self.tech.pk))
        self.http.post(reverse('ticket_create'), self._update_data(start_time_slot='11:00'))
        statuses = list(MaintenanceTicket.objects.order_by('pk').values_list('technician', 'status'))
        self.assertEqual(statuses, [(self.tech.pk, 'planned'), (None, 'pending')])

    def test_create_requires_description(self):
        """Pas d'intervention sans consigne : description obligatoire, aussi pour le navigateur."""
        response = self.http.post(reverse('ticket_create'), self._update_data(description=''))
        self.assertEqual(MaintenanceTicket.objects.count(), 0)
        self.assertIn('description', response.context['form'].errors)
        self.assertContains(self.http.get(reverse('ticket_create')), 'required id="id_description"')

    def test_create_refuses_schedule_conflict(self):
        """À la création aussi, un créneau qui chevauche le planning du technicien est refusé."""
        self._ticket(technician=self.tech)
        response = self.http.post(reverse('ticket_create'), self._update_data(technician=self.tech.pk))
        self.assertContains(response, 'Conflit de planning')
        self.assertEqual(MaintenanceTicket.objects.count(), 1)

    def test_assign_and_unassign_by_form(self):
        """Assigner en modification donne « Planifié » ; vider le technicien ramène à « En attente »."""
        ticket = self._ticket()
        self.assertIn('technician', self.http.get(reverse('ticket_update', args=[ticket.pk])).context['form'].fields)
        self.http.post(reverse('ticket_update', args=[ticket.pk]), self._update_data(technician=self.tech.pk, status='done'))
        ticket.refresh_from_db()
        self.assertEqual((ticket.technician, ticket.status), (self.tech, 'planned'))
        self.http.post(reverse('ticket_reassign', args=[ticket.pk]), self._update_data(technician=''))
        ticket.refresh_from_db()
        self.assertEqual((ticket.technician, ticket.status), (None, 'pending'))

    def test_model_rule(self):
        """Le modèle recalcule En attente / Planifié, même si un autre statut « pas commencé » est donné."""
        self.assertEqual(self._ticket(technician=self.tech, status='pending').status, 'planned')
        self.assertEqual(self._ticket(status='planned').status, 'pending')
        ticket = self._ticket(technician=self.tech)
        ticket.technician = None
        ticket.save(update_fields=['technician'])
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'pending')

    def test_field_statuses_are_never_recalculated(self):
        """En cours, Terminé, À replanifier et Annulé ne sont pas touchés par la règle."""
        for status in ('in_progress', 'done', 'to_reschedule', 'canceled'):
            ticket = self._ticket(status=status)
            ticket.save()
            ticket.refresh_from_db()
            self.assertEqual(ticket.status, status)

    def test_follow_up_ticket_stays_pending(self):
        """Le ticket de suite d'une clôture « à replanifier » naît « En attente », sans technicien."""
        from maintenance.services import reschedule_ticket
        ticket = self._ticket(technician=self.tech)
        ticket.status, ticket.effective_start = 'in_progress', timezone.now() - timedelta(hours=1)
        ticket.save()
        follow_up = reschedule_ticket(ticket, report='Pièce manquante')
        self.assertEqual((follow_up.status, follow_up.technician), ('pending', None))

    def test_api_status_is_read_only_and_technician_refused_at_creation(self):
        """API : le statut envoyé est ignoré, un technicien à la création est refusé, l'assignation fixe le statut."""
        payload = {
            'equipment': self.equipment.id, 'type': 'repair', 'status': 'done',
            'planned_start': self.start.isoformat(), 'planned_end': (self.start + timedelta(hours=1)).isoformat(),
        }
        refused = self.api.post('/api/v1/tickets/', {**payload, 'technician': self.tech.pk}, format='json')
        self.assertEqual(refused.status_code, 400)
        self.assertIn('technician', refused.data)
        created = self.api.post('/api/v1/tickets/', payload, format='json')
        self.assertEqual((created.status_code, created.data['status']), (201, 'pending'))
        url = f"/api/v1/tickets/{created.data['id']}/"
        self.assertEqual(self.api.patch(url, {'technician': self.tech.pk}, format='json').data['status'], 'planned')
        self.assertEqual(self.api.patch(url, {'status': 'done'}, format='json').data['status'], 'planned')
        self.assertEqual(self.api.patch(url, {'technician': None}, format='json').data['status'], 'pending')

    def test_data_migration_aligns_statuses(self):
        """La migration 0005 corrige les statuts incohérents et le titre de leurs événements."""
        import importlib
        from django.apps import apps
        from maintenance.calendars import assignment_events
        migration = importlib.import_module('maintenance.migrations.0005_align_not_started_status')
        assigned = self._ticket(technician=self.tech)
        unassigned = self._ticket()
        done = self._ticket(technician=self.tech, status='done')
        # État d'avant : statuts posés sans passer par save().
        MaintenanceTicket.objects.filter(pk=assigned.pk).update(status='pending')
        MaintenanceTicket.objects.filter(pk=unassigned.pk).update(status='planned')
        assigned.event.title = assigned.event.title.replace('[PLANIFIÉ]', '[EN ATTENTE]')
        assigned.event.save()
        migration.align_not_started_status(apps, None)
        for ticket, expected in ((assigned, 'planned'), (unassigned, 'pending'), (done, 'done')):
            ticket.refresh_from_db()
            self.assertEqual(ticket.status, expected)
        self.assertIn('[PLANIFIÉ]', assigned.event.title)
        self.assertTrue(all('[PLANIFIÉ]' in e.title for e in assignment_events(assigned)))


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DispatchPlanningTestCase(TestCase):
    """Écran de modification : le planning du technicien choisi s'affiche sous le formulaire."""

    def setUp(self):
        CustomUser.objects.create_user(username='chef_dp', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_dp', password='Password123!', role='technician').technician_profile
        client_obj = Client.objects.create(name='Client Dp', address='1 rue Dp')
        building = Building.objects.create(client=client_obj, name='Site Dp', address='1 rue Dp')
        self.equipment = Equipment.objects.create(
            building=building, name='Clim', equipment_type=EquipmentType.objects.create(name='Clim'),
            serial_number='CL-1', installed_at=date(2025, 1, 1),
        )
        self.start = timezone.make_aware(timezone.datetime(2026, 12, 17, 9, 0))
        self.http = HttpClient()
        self.http.login(username='chef_dp', password='Password123!')

    def _ticket(self, **extra):
        return MaintenanceTicket.objects.create(
            equipment=self.equipment, type='repair',
            planned_start=self.start, planned_end=self.start + timedelta(hours=1), **extra,
        )

    def test_planning_section_only_when_dispatching(self):
        """Présent à la création et en modification d'un ticket non démarré, absent sur un ticket démarré."""
        self.assertContains(self.http.get(reverse('ticket_update', args=[self._ticket().pk])), 'id="dispatch-planning-section"')
        self.assertContains(self.http.get(reverse('ticket_create')), 'id="dispatch-planning-section"')
        started = self._ticket(technician=self.tech)
        MaintenanceTicket.objects.filter(pk=started.pk).update(status='in_progress')
        response = self.http.get(reverse('ticket_update', args=[started.pk]), follow=True)
        self.assertNotContains(response, 'id="dispatch-planning-section"')

    def test_events_exclude_ticket_being_dispatched(self):
        """Le planning du technicien n'affiche pas le ticket en cours de modification."""
        ticket = self._ticket(technician=self.tech)
        other = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech, type='repair',
            planned_start=self.start.replace(hour=14), planned_end=self.start.replace(hour=15),
        )
        data = self.http.get(reverse('api_events'), {'technician': self.tech.pk, 'exclude': ticket.pk}).json()
        self.assertEqual([e['id'] for e in data], [other.pk])


    def test_reassign_button_only_when_planned(self):
        """« Réassigner » n'existe que pour un ticket planifié et ouvre le choix du technicien avec son planning."""
        ticket = self._ticket(technician=self.tech)
        reassign_url = reverse('ticket_reassign', args=[ticket.pk])
        self.assertContains(self.http.get(reverse('ticket_detail', args=[ticket.pk])), reassign_url)
        response = self.http.get(reassign_url)
        self.assertFalse(response.context['form'].fields['technician'].disabled)
        self.assertTrue(response.context['form'].fields['description'].disabled)
        self.assertContains(response, 'id="dispatch-planning-section"')
        pending = self._ticket()
        self.assertNotContains(self.http.get(reverse('ticket_detail', args=[pending.pk])), reverse('ticket_reassign', args=[pending.pk]))
        self.assertRedirects(self.http.get(reverse('ticket_reassign', args=[pending.pk])), reverse('ticket_detail', args=[pending.pk]))

    def test_planned_edit_changes_description_only(self):
        """« Modifier » un ticket planifié ne change que la description : ni technicien, ni créneau."""
        other = CustomUser.objects.create_user(username='tech_dp2', password='Password123!', role='technician').technician_profile
        ticket = self._ticket(technician=self.tech)
        response = self.http.get(reverse('ticket_update', args=[ticket.pk]))
        self.assertTrue(response.context['form'].fields['technician'].disabled)
        self.assertNotContains(response, 'id="dispatch-planning-section"')
        self.http.post(reverse('ticket_update', args=[ticket.pk]), {
            'client': self.equipment.building.client_id, 'building': self.equipment.building_id,
            'equipment': self.equipment.pk, 'technician': other.pk, 'type': 'emergency',
            'planned_date': '2026-12-20', 'start_time_slot': '15:00', 'duration_seconds': 7200,
            'description': 'Bruit anormal au démarrage',
        })
        ticket.refresh_from_db()
        self.assertEqual(ticket.description, 'Bruit anormal au démarrage')
        self.assertEqual((ticket.technician, ticket.type, ticket.planned_start), (self.tech, 'repair', self.start))

    def test_technician_choices_show_username(self):
        """La liste des techniciens affiche le nom suivi de l'identifiant de connexion."""
        ticket = self._ticket()
        response = self.http.get(reverse('ticket_update', args=[ticket.pk]))
        self.assertContains(response, f"{self.tech} (tech_dp)")

    def test_cancel_ticket(self):
        """Annulation par la gestion : motif obligatoire devenu rapport, sortie du planning du technicien."""
        from maintenance.calendars import assignment_events
        ticket = self._ticket(technician=self.tech)
        url = reverse('ticket_cancel', args=[ticket.pk])
        self.assertContains(self.http.get(reverse('ticket_detail', args=[ticket.pk])), url)
        self.assertEqual(self.http.post(url, {'report': '  '}).status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'planned')

        response = self.http.post(url, {'report': 'Le client a rappelé : la panne est résolue.'})
        self.assertRedirects(response, reverse('ticket_detail', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'canceled')
        self.assertEqual(ticket.intervention_report, 'Le client a rappelé : la panne est résolue.')
        self.assertEqual(list(assignment_events(ticket)), [])
        self.assertIsNotNone(ticket.event)
        data = self.http.get(reverse('api_events'), {'technician': self.tech.pk}).json()
        self.assertNotIn(ticket.pk, [e['id'] for e in data])

    def test_cancel_only_before_start(self):
        """Un ticket démarré ou clôturé ne peut pas être annulé ; une maintenance peut l'être, avec un avertissement."""
        started = self._ticket(technician=self.tech)
        MaintenanceTicket.objects.filter(pk=started.pk).update(status='in_progress')
        url = reverse('ticket_cancel', args=[started.pk])
        self.assertRedirects(self.http.post(url, {'report': 'x'}), reverse('ticket_detail', args=[started.pk]))
        started.refresh_from_db()
        self.assertEqual(started.status, 'in_progress')
        maintenance = MaintenanceTicket.objects.create(
            equipment=self.equipment, type='maintenance', planned_start=self.start, planned_end=self.start + timedelta(hours=1),
        )
        self.assertContains(self.http.get(reverse('ticket_cancel', args=[maintenance.pk])), 'en principe obligatoire')

@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TicketListCreatedAtTestCase(TestCase):
    """La liste des interventions affiche la date de création de chaque ticket."""

    def test_created_at_column(self):
        CustomUser.objects.create_user(username='chef_ca', password='Password123!', role='manager')
        client_obj = Client.objects.create(name='Client Ca', address='1 rue Ca')
        building = Building.objects.create(client=client_obj, name='Site Ca', address='1 rue Ca')
        equipment = Equipment.objects.create(
            building=building, name='Porte', equipment_type=EquipmentType.objects.create(name='Porte'),
            serial_number='PO-CA', installed_at=date(2025, 1, 1),
        )
        start = timezone.make_aware(timezone.datetime(2026, 12, 18, 9, 0))
        ticket = MaintenanceTicket.objects.create(equipment=equipment, type='repair', planned_start=start, planned_end=start + timedelta(hours=1))
        created = timezone.make_aware(timezone.datetime(2026, 10, 9, 14, 25))
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(created_at=created)
        http = HttpClient()
        http.login(username='chef_ca', password='Password123!')
        response = http.get(reverse('ticket_list'))
        self.assertContains(response, 'Créé le')
        self.assertContains(response, '09/10/2026')
        self.assertContains(response, '14:25')

    def test_sort_by_created_at(self):
        """Tri par en-tête : date de création décroissante puis croissante ; par défaut, dernier ticket créé en premier."""
        CustomUser.objects.create_user(username='chef_tri', password='Password123!', role='manager')
        client_obj = Client.objects.create(name='Client Tri', address='1 rue Tri')
        building = Building.objects.create(client=client_obj, name='Site Tri', address='1 rue Tri')
        equipment = Equipment.objects.create(
            building=building, name='Pompe', equipment_type=EquipmentType.objects.create(name='Pompe'),
            serial_number='PO-TRI', installed_at=date(2025, 1, 1),
        )
        base = timezone.make_aware(timezone.datetime(2027, 3, 1, 9, 0))
        # a : prévu le plus tard, créé le plus tôt ; b : l'inverse.
        a = MaintenanceTicket.objects.create(equipment=equipment, type='repair', planned_start=base + timedelta(days=5), planned_end=base + timedelta(days=5, hours=1))
        b = MaintenanceTicket.objects.create(equipment=equipment, type='repair', planned_start=base, planned_end=base + timedelta(hours=1))
        MaintenanceTicket.objects.filter(pk=a.pk).update(created_at=base - timedelta(days=10))
        MaintenanceTicket.objects.filter(pk=b.pk).update(created_at=base - timedelta(days=1))
        http = HttpClient()
        http.login(username='chef_tri', password='Password123!')
        url = reverse('ticket_list')
        ids = lambda params: [t.pk for t in http.get(url, params).context['tickets'] if t.pk in (a.pk, b.pk)]
        self.assertEqual(ids({}), [b.pk, a.pk])
        self.assertEqual(ids({'sort': 'created_at', 'order': 'desc'}), [b.pk, a.pk])
        self.assertEqual(ids({'sort': 'created_at', 'order': 'asc'}), [a.pk, b.pk])
        self.assertEqual(ids({'sort': 'inconnu'}), [b.pk, a.pk])
        response = http.get(url, {'sort': 'created_at', 'order': 'desc', 'status': 'pending'})
        self.assertContains(response, 'status=pending&amp;tab=toutes&sort=created_at&order=asc')

    def test_finished_ticket_is_not_shown_live(self):
        """Une intervention terminée affiche « Réalisé le » avec sa date, pas « EN DIRECT » ; une en cours affiche « EN DIRECT »."""
        CustomUser.objects.create_user(username='chef_live', password='Password123!', role='manager')
        tech = CustomUser.objects.create_user(username='tech_live', password='Password123!', role='technician').technician_profile
        client_obj = Client.objects.create(name='Client Live', address='1 rue Live')
        building = Building.objects.create(client=client_obj, name='Site Live', address='1 rue Live')
        equipment = Equipment.objects.create(
            building=building, name='Groupe', equipment_type=EquipmentType.objects.create(name='Groupe'),
            serial_number='GR-1', installed_at=date(2025, 1, 1),
        )
        planned = timezone.make_aware(timezone.datetime(2026, 9, 30, 12, 30))
        real = timezone.make_aware(timezone.datetime(2026, 10, 1, 0, 7))
        MaintenanceTicket.objects.create(
            equipment=equipment, technician=tech, type='emergency', status='done',
            planned_start=planned, planned_end=planned + timedelta(hours=1),
            effective_start=real, effective_end=real + timedelta(minutes=7),
        )
        http = HttpClient()
        http.login(username='chef_live', password='Password123!')
        response = http.get(reverse('ticket_list'), {'status': 'done'})
        self.assertNotContains(response, 'EN DIRECT')
        self.assertContains(response, 'Réalisé le 01/10/2026')
        self.assertContains(response, 'Prévu 30/09/2026 12:30')
        MaintenanceTicket.objects.update(status='in_progress', effective_end=None)
        self.assertContains(http.get(reverse('ticket_list'), {'status': 'in_progress'}), 'EN DIRECT depuis 00:07')


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProtectedMediaTestCase(TestCase):
    """/media/ : photos visibles par la gestion et par les techniciens des tickets concernés, pas par les autres."""

    def setUp(self):
        import shutil, tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from maintenance.models import InterventionPhoto
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

        self.manager = CustomUser.objects.create_user(username='chef_med', password='Password123!', role='manager')
        self.tech = CustomUser.objects.create_user(username='tech_med', password='Password123!', role='technician')
        self.other = CustomUser.objects.create_user(username='tech_med2', password='Password123!', role='technician')
        client_obj = Client.objects.create(name='Client Med', address='1 rue Med')
        building = Building.objects.create(client=client_obj, name='Site Med', address='1 rue Med')
        equipment = Equipment.objects.create(
            building=building, name='Pompe', equipment_type=EquipmentType.objects.create(name='Pompe'),
            serial_number='PO-MED', installed_at=date(2025, 1, 1),
        )
        start = timezone.now()
        self.ticket = MaintenanceTicket.objects.create(
            equipment=equipment, technician=self.tech.technician_profile, type='repair',
            planned_start=start, planned_end=start + timedelta(hours=1),
        )
        photo = InterventionPhoto.objects.create(
            ticket=self.ticket, uploaded_by=self.tech,
            image=SimpleUploadedFile('vanne.jpg', b'photo-bytes', content_type='image/jpeg'),
        )
        self.url = photo.image.url
        self.http = HttpClient()

    def _get(self, username=None):
        self.http.logout()
        if username:
            self.http.login(username=username, password='Password123!')
        return self.http.get(self.url)

    def test_access_rules(self):
        self.assertEqual(self._get().status_code, 404)
        self.assertEqual(self._get('tech_med2').status_code, 404)
        for username in ('chef_med', 'tech_med'):
            response = self._get(username)
            self.assertEqual(response.status_code, 200, username)
            self.assertEqual(response['X-Accel-Redirect'], '/protected-media/' + self.url[len('/media/'):])
            self.assertEqual(response['Content-Type'], 'image/jpeg')

    def test_technician_of_a_linked_ticket(self):
        """Le technicien d'un ticket de suite voit les photos de l'intervention d'origine."""
        start = timezone.now()
        MaintenanceTicket.objects.create(
            equipment=self.ticket.equipment, technician=self.other.technician_profile, type='repair',
            planned_start=start, planned_end=start + timedelta(hours=1),
            description=f"Suite de l'intervention #{self.ticket.pk} (à replanifier le …).",
        )
        self.assertEqual(self._get('tech_med2').status_code, 200)

    def test_mobile_jwt_and_path_traversal(self):
        from rest_framework_simplejwt.tokens import AccessToken
        self.http.logout()
        token = AccessToken.for_user(self.tech)
        self.assertEqual(self.http.get(self.url, HTTP_AUTHORIZATION=f'Bearer {token}').status_code, 200)
        self.http.login(username='chef_med', password='Password123!')
        self.assertEqual(self.http.get('/media/../manage.py').status_code, 404)

    def test_list_shows_technician_username(self):
        """La colonne Technicien de la liste affiche l'identifiant de connexion."""
        CustomUser.objects.create_user(username='chef_un', password='Password123!', role='manager')
        tech = CustomUser.objects.create_user(
            username='technicien_99', password='Password123!', role='technician', first_name='Léa', last_name='Dupont',
        ).technician_profile
        client_obj = Client.objects.create(name='Client Un', address='1 rue Un')
        building = Building.objects.create(client=client_obj, name='Site Un', address='1 rue Un')
        equipment = Equipment.objects.create(
            building=building, name='Porte', equipment_type=EquipmentType.objects.create(name='Porte'),
            serial_number='PO-UN', installed_at=date(2025, 1, 1),
        )
        start = timezone.make_aware(timezone.datetime(2027, 1, 5, 9, 0))
        MaintenanceTicket.objects.create(equipment=equipment, technician=tech, type='repair', planned_start=start, planned_end=start + timedelta(hours=1))
        http = HttpClient()
        http.login(username='chef_un', password='Password123!')
        self.assertContains(http.get(reverse('ticket_list'), {'tab': 'toutes'}), '>technicien_99</span>')


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class TicketDeletionTestCase(TestCase):
    """Suppression d'une intervention (superadmin, web et admin Django) : non démarrée ou annulée seulement."""

    def setUp(self):
        self.admin = CustomUser.objects.create_superuser(username='root_del', password='pass', email='r@d.be', role='admin')
        tech_user = CustomUser.objects.create_user(username='tech_del_web', password='pass', role='technician')
        self.tech = Technician.objects.get(user=tech_user)
        client_obj = Client.objects.create(name='Del Web', address='Rue W', contact_name='W', email='w@w.be')
        building = Building.objects.create(client=client_obj, name='Lieu W', address='Rue W')
        eq_type = EquipmentType.objects.create(name='Pompe W')
        self.equipment = Equipment.objects.create(
            building=building, name='Pompe W1', equipment_type=eq_type, serial_number='SN-W1', installed_at='2024-01-01',
        )
        self.http = HttpClient()
        self.http.login(username='root_del', password='pass')

    def make_ticket(self, status_code):
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1),
        )
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(status=status_code)
        ticket.refresh_from_db()
        return ticket

    def test_delete_requires_post(self):
        ticket = self.make_ticket('planned')
        response = self.http.get(reverse('ticket_delete', args=[ticket.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(MaintenanceTicket.objects.filter(pk=ticket.pk).exists())

    def test_web_deletion_depends_on_status(self):
        for status_code in ('pending', 'planned', 'canceled', 'in_progress', 'to_reschedule', 'done'):
            with self.subTest(status=status_code):
                ticket = self.make_ticket(status_code)
                deletable = ticket.is_deletable
                detail = self.http.get(reverse('ticket_detail', args=[ticket.pk]))
                self.assertEqual(reverse('ticket_delete', args=[ticket.pk]) in detail.content.decode(), deletable)
                self.http.post(reverse('ticket_delete', args=[ticket.pk]))
                self.assertEqual(MaintenanceTicket.objects.filter(pk=ticket.pk).exists(), not deletable)
        self.assertEqual(
            sorted(MaintenanceTicket.objects.values_list('status', flat=True)), ['done', 'in_progress', 'to_reschedule'],
        )

    def test_refusal_message(self):
        ticket = self.make_ticket('done')
        response = self.http.post(reverse('ticket_delete', args=[ticket.pk]), follow=True)
        self.assertContains(response, "ne peut pas être supprimée")

    def test_django_admin_cannot_delete_started_ticket(self):
        done = self.make_ticket('done')
        planned = self.make_ticket('planned')
        url = lambda t: reverse('admin:maintenance_maintenanceticket_delete', args=[t.pk])
        self.assertEqual(self.http.get(url(done)).status_code, 403)
        self.assertEqual(self.http.get(url(planned)).status_code, 200)
        changelist = self.http.get(reverse('admin:maintenance_maintenanceticket_changelist'))
        self.assertNotContains(changelist, 'delete_selected')


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class TechnicianRoleChangeTestCase(TestCase):
    """
    Un technicien cesse d'être intervenant terrain (case décochée, phase 11 : plus de rôle) : refusé tant qu'il a
    des interventions planifiées ou en cours ; sinon son profil est désactivé (pas supprimé) et l'historique garde
    son nom.
    """

    def setUp(self):
        self.admin = CustomUser.objects.create_user(username='admin_role', password='pass', role='admin')
        self.tech_user = CustomUser.objects.create_user(
            username='tech_role', password='pass', role='technician', first_name='Tom', last_name='Role',
        )
        self.tech = Technician.objects.get(user=self.tech_user)
        client_obj = Client.objects.create(name='Role Corp', address='Rue R', contact_name='R', email='r@r.be')
        building = Building.objects.create(client=client_obj, name='Lieu R', address='Rue R')
        eq_type = EquipmentType.objects.create(name='Pompe R')
        self.equipment = Equipment.objects.create(
            building=building, name='Pompe R1', equipment_type=eq_type, serial_number='SN-R1', installed_at='2024-01-01',
        )
        self.http = HttpClient()
        self.http.login(username='admin_role', password='pass')

    def make_ticket(self, status_code):
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1),
        )
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(status=status_code)
        return ticket

    def set_field_worker(self, field_worker):
        data = {'username': 'tech_role', 'first_name': 'Tom', 'last_name': 'Role', 'email': 'tom@r.be',
                'language': 'fr', 'is_active': 'on',
                'groups': [str(pk) for pk in self.tech_user.groups.values_list('pk', flat=True)]}
        if field_worker:
            data['is_field_worker'] = 'on'
        return self.http.post(reverse('user_edit', args=[self.tech_user.pk]), data)

    def test_status_removal_refused_with_open_ticket(self):
        for status_code in ('planned', 'in_progress'):
            with self.subTest(status=status_code):
                ticket = self.make_ticket(status_code)
                response = self.set_field_worker(False)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "réassignez-la avant de lui retirer le statut d&#x27;intervenant terrain")
                self.tech_user.refresh_from_db()
                self.assertTrue(self.tech_user.is_field_worker)
                ticket.refresh_from_db()
                self.assertEqual(ticket.technician, self.tech)
                MaintenanceTicket.objects.filter(pk=ticket.pk).delete()

    def test_status_removal_keeps_history_and_deactivates_profile(self):
        closed = [self.make_ticket(status_code) for status_code in ('done', 'to_reschedule', 'canceled')]
        response = self.set_field_worker(False)
        self.assertEqual(response.status_code, 302)
        self.tech_user.refresh_from_db()
        self.assertFalse(self.tech_user.is_field_worker)
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.is_active)
        for ticket in closed:
            ticket.refresh_from_db()
            self.assertEqual(ticket.technician, self.tech)

        # Redevenu intervenant terrain : même profil, réactivé.
        self.set_field_worker(True)
        self.tech.refresh_from_db()
        self.assertTrue(self.tech.is_active)
        self.assertEqual(Technician.objects.filter(user=self.tech_user).count(), 1)

    def test_manual_deactivation_survives_other_edits(self):
        """Un technicien désactivé à la main n'est pas réactivé par une simple modification de son compte."""
        self.tech.is_active = False
        self.tech.save()
        self.set_field_worker(True)
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.is_active)

    def test_inactive_technician_cannot_receive_new_ticket(self):
        self.tech.is_active = False
        self.tech.save()
        manager = CustomUser.objects.create_user(username='mgr_role', password='pass', role='manager')
        from maintenance.forms import MaintenanceTicketForm
        self.assertNotIn(self.tech, MaintenanceTicketForm().fields['technician'].queryset)
        # Déjà assigné : il reste dans la liste de son ticket.
        ticket = self.make_ticket('done')
        self.assertIn(self.tech, MaintenanceTicketForm(instance=ticket).fields['technician'].queryset)

        from rest_framework.test import APIClient
        api = APIClient()
        api.force_authenticate(manager)
        pending = MaintenanceTicket.objects.create(
            equipment=self.equipment, planned_start=timezone.now() + timedelta(days=2),
            planned_end=timezone.now() + timedelta(days=2, hours=1),
        )
        r = api.patch(f'/api/v1/tickets/{pending.pk}/', {'technician': self.tech.pk})
        self.assertEqual(r.status_code, 400)
        self.assertIn('technician', r.data)


@override_settings(
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']
)
class TechnicianAccountRemovalTestCase(TestCase):
    """
    Suppression logique et désactivation du compte d'un technicien : refusées tant qu'il a des
    interventions planifiées ou en cours ; sinon le compte ne se connecte plus et l'historique garde son nom.
    """

    def setUp(self):
        CustomUser.objects.create_user(username='admin_acc', password='pass', role='admin')
        self.tech_user = CustomUser.objects.create_user(username='tech_acc', password='pass', role='technician')
        self.tech = Technician.objects.get(user=self.tech_user)
        client_obj = Client.objects.create(name='Acc Corp', address='Rue C', contact_name='C', email='c@c.be')
        building = Building.objects.create(client=client_obj, name='Lieu C', address='Rue C')
        eq_type = EquipmentType.objects.create(name='Pompe C')
        self.equipment = Equipment.objects.create(
            building=building, name='Pompe C1', equipment_type=eq_type, serial_number='SN-C1', installed_at='2024-01-01',
        )
        self.http = HttpClient()
        self.http.login(username='admin_acc', password='pass')

    def make_ticket(self, status_code):
        now = timezone.now()
        ticket = MaintenanceTicket.objects.create(
            equipment=self.equipment, technician=self.tech,
            planned_start=now + timedelta(days=1), planned_end=now + timedelta(days=1, hours=1),
        )
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(status=status_code)
        return ticket

    def test_delete_requires_post(self):
        self.assertEqual(self.http.get(reverse('user_delete', args=[self.tech_user.pk])).status_code, 405)
        self.tech_user.refresh_from_db()
        self.assertFalse(self.tech_user.is_deleted)

    def test_soft_delete_refused_with_open_ticket(self):
        for status_code in ('planned', 'in_progress'):
            with self.subTest(status=status_code):
                ticket = self.make_ticket(status_code)
                response = self.http.post(reverse('user_delete', args=[self.tech_user.pk]), follow=True)
                self.assertContains(response, 'avant de supprimer son compte')
                self.tech_user.refresh_from_db()
                self.assertFalse(self.tech_user.is_deleted)
                self.assertTrue(self.tech_user.is_active)
                MaintenanceTicket.objects.filter(pk=ticket.pk).delete()

    def test_soft_delete_blocks_login_and_keeps_history(self):
        done = self.make_ticket('done')
        self.http.post(reverse('user_delete', args=[self.tech_user.pk]))
        self.tech_user.refresh_from_db()
        self.assertTrue(self.tech_user.is_deleted)
        self.assertFalse(self.tech_user.is_active)
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.is_active)
        done.refresh_from_db()
        self.assertEqual(done.technician, self.tech)
        # Plus de connexion : ni web, ni jeton de l'application.
        self.assertFalse(HttpClient().login(username='tech_acc', password='pass'))
        from rest_framework.test import APIClient
        r = APIClient().post('/api/v1/auth/token/', {'username': 'tech_acc', 'password': 'pass'})
        self.assertEqual(r.status_code, 401)

    def test_deactivation_refused_with_open_ticket(self):
        self.make_ticket('in_progress')
        response = self.http.post(reverse('user_edit', args=[self.tech_user.pk]), {
            'username': 'tech_acc', 'first_name': '', 'last_name': '', 'email': 't@c.be',
            'role': 'technician', 'language': 'fr', 'is_field_worker': 'on',
        })
        self.assertContains(response, 'avant de désactiver son compte')
        self.tech_user.refresh_from_db()
        self.assertTrue(self.tech_user.is_active)

    def test_deactivation_then_reactivation_follows_profile(self):
        data = {'username': 'tech_acc', 'first_name': '', 'last_name': '', 'email': 't@c.be',
                'role': 'technician', 'language': 'fr', 'is_field_worker': 'on'}
        self.http.post(reverse('user_edit', args=[self.tech_user.pk]), data)
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.is_active)
        self.http.post(reverse('user_edit', args=[self.tech_user.pk]), {**data, 'is_active': 'on'})
        self.tech.refresh_from_db()
        self.assertTrue(self.tech.is_active)

    def test_django_admin_cannot_hard_delete_accounts(self):
        """Admin Django : pas de suppression définitive d'un compte ; un profil technicien avec interventions est protégé."""
        superuser = CustomUser.objects.create_superuser(username='root_acc', password='pass', email='r@c.be', role='admin')
        admin_http = HttpClient()
        admin_http.force_login(superuser)
        self.make_ticket('done')
        self.assertEqual(admin_http.get(reverse('admin:accounts_customuser_delete', args=[self.tech_user.pk])).status_code, 403)
        self.assertNotContains(admin_http.get(reverse('admin:accounts_customuser_changelist')), 'delete_selected')
        # Supprimer le profil technicien qui a une intervention : refusé, rien ne bouge.
        admin_http.post(reverse('admin:maintenance_technician_delete', args=[self.tech.pk]), {'post': 'yes'})
        self.assertTrue(Technician.objects.filter(pk=self.tech.pk).exists())
        self.assertEqual(MaintenanceTicket.objects.get(status='done').technician, self.tech)
        # La case « supprimé » n'est pas modifiable dans l'admin (elle contournerait les contrôles).
        change = admin_http.get(reverse('admin:accounts_customuser_change', args=[self.tech_user.pk]))
        self.assertNotContains(change, 'name="is_deleted"')
