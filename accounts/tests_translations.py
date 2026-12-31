"""
Fichier : tests_translations.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Écrans et messages des droits (chantier « Permissions ») traduits en FR / NL / EN / AR : fiche
              utilisateur, rôles, page 403, refus d'activation d'un profil technicien, noms des permissions.
"""

import re

from django.conf import settings
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from accounts.models import CustomUser
from maintenance.models import Technician, TicketType
from system.models import SystemConfiguration

FAST = dict(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])


@override_settings(**FAST)
class RightsScreensTranslationTestCase(TestCase):

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='tr_root', email='r@example.com', password='pass')
        self.target = CustomUser.objects.create_user(username='tr_target', password='pass', role='manager')
        self.client.force_login(self.root)

    def page(self, language, url):
        self.root.language = language
        self.root.save()
        return self.client.get(url)

    def test_rights_screens(self):
        expected = {
            reverse('user_detail', args=[self.target.pk]): {
                'fr': ('Droits effectifs', 'Historique des droits', 'Accorder un droit temporaire'),
                'nl': ('Effectieve rechten', 'Rechtengeschiedenis', 'Een tijdelijk recht toekennen'),
                'en': ('Effective permissions', 'Permission history', 'Grant a temporary permission'),
            },
            reverse('group_list'): {
                'fr': ('Rôles', 'par défaut'),
                'nl': ('Rollen', 'standaard'),
                'en': ('Roles', 'default'),
            },
            reverse('user_list'): {
                'fr': ('Filtrer les utilisateurs', 'Tous les groupes'),
                'nl': ('Gebruikers filteren', 'Alle groepen'),
                'en': ('Filter users', 'All groups'),
            },
        }
        for url, by_language in expected.items():
            for language, texts in by_language.items():
                response = self.page(language, url)
                for text in texts:
                    self.assertContains(response, text, msg_prefix=f'{language} {url}')

    def test_forbidden_page(self):
        nobody = CustomUser.objects.create_user(username='tr_nobody', password='pass', role=None)
        self.client.force_login(nobody)
        for language, text in (('fr', 'Accès refusé'), ('nl', 'Toegang geweigerd'), ('en', 'Access denied')):
            nobody.language = language
            nobody.save()
            response = self.client.get(reverse('user_list'))
            self.assertContains(response, text, status_code=403, msg_prefix=language)

    def test_technician_activation_refusal(self):
        former = CustomUser.objects.create_user(username='tr_former', password='pass', role=None, is_field_worker=True)
        former.is_field_worker = False
        former.save()
        technician = Technician.objects.get(user=former)
        url = f"{reverse('technician_detail', args=[technician.pk])}?tab=profil"
        for language, text in (('nl', 'geen actieve buitendienstmedewerker'), ('en', 'not an active field worker')):
            self.root.language = language
            self.root.save()
            response = self.client.post(url, {'is_active': 'on', 'specialties_str': ''})
            self.assertContains(response, text, msg_prefix=language)

    def test_permission_names(self):
        permission = Permission.objects.get(content_type__app_label='accounts', codename='manage_user_permissions')
        for language, text in (('fr', 'Peut attribuer des groupes'), ('nl', 'Kan groepen en rechten'),
                               ('en', 'Can assign groups and permissions')):
            with translation.override(language):
                self.assertIn(text, str(translation.gettext(permission.name)), language)


@override_settings(**FAST)
class ArabicTestCase(TestCase):
    """Arabe : textes traduits, page en miroir (droite à gauche), les autres langues restent de gauche à droite."""

    def setUp(self):
        self.root = CustomUser.objects.create_superuser(username='ar_root', email='r@example.com', password='pass',
                                                        language='ar', is_field_worker=True)
        config = SystemConfiguration.get_instance()
        config.company_name = 'Ma Société'
        config.save()
        self.client.force_login(self.root)

    def test_pages_are_mirrored(self):
        for name, text in (('dashboard', 'لوحة التحكم'), ('client_list', 'إدارة العملاء'), ('ticket_list', 'قائمة التدخلات'),
                           ('user_list', 'مستخدم جديد'), ('maintenance_calendar', 'تقويم التدخلات'),
                           ('technician_profile', 'ملفي الشخصي')):
            response = self.client.get(reverse(name))
            self.assertContains(response, '<html lang="ar" dir="rtl"', msg_prefix=name)
            self.assertContains(response, text, msg_prefix=name)
            self.assertEqual(response.headers['Content-Language'], 'ar')

    def test_other_languages_stay_left_to_right(self):
        for language in ('fr', 'nl', 'en'):
            self.root.language = language
            self.root.save()
            self.assertNotContains(self.client.get(reverse('dashboard')), 'dir="rtl"', msg_prefix=language)

    def test_login_follows_the_browser(self):
        self.client.logout()
        for name in ('login', 'technician_login'):
            response = self.client.get(reverse(name), HTTP_ACCEPT_LANGUAGE='ar-MA,ar;q=0.9')
            self.assertContains(response, '<html lang="ar" dir="rtl"', msg_prefix=name)

    def test_calendar_locale(self):
        CustomUser.objects.create_user(username='ar_tech', password='pass', role='technician', is_field_worker=True)
        response = self.client.get(reverse('maintenance_calendar'))
        self.assertContains(response, 'locales/ar.js')
        self.assertContains(response, "SMO_CALENDAR_LOCALE = 'ar-u-hc-h23-nu-latn'")

    def test_plural_forms(self):
        with translation.override('ar'):
            texts = [translation.ngettext('%(counter)s technicien', '%(counter)s techniciens', n) % {'counter': n}
                     for n in (0, 1, 2, 3, 11, 100)]
        self.assertEqual(texts, ['لا تقنيين', 'تقني واحد', 'تقنيان', '3 تقنيين', '11 تقنيًا', '100 تقني'])

    def test_core_ticket_types_have_an_arabic_label(self):
        with translation.override('ar'):
            self.assertEqual(TicketType.objects.get(code='repair').label, 'إصلاح عطل')
            self.assertEqual(TicketType(code='x', label_fr='Audit').label, 'Audit')

    def test_templates_use_logical_classes(self):
        """Une classe gauche / droite (ml-, right-0, text-left…) ne s'inverserait pas en arabe."""
        physical = re.compile(r'[\s"\'`:}]-?(?:(?:ml|mr|pl|pr|left|right|border-[lr])-(?:\d|auto|\[)|text-(?:left|right)(?=[\s"\']))')
        # Gabarits non traduits (documents imprimés en français) et application schedule d'origine.
        excluded = {'building_labels.html', 'equipment_label.html', 'equipment_public_report.html'}
        for path in settings.BASE_DIR.glob('**/templates/**/*.html'):
            parts = path.relative_to(settings.BASE_DIR).parts
            if parts[0] in ('schedule', 'venv', '.venv') or path.name in excluded:
                continue
            self.assertIsNone(physical.search(path.read_text(encoding='utf-8')), path)
