"""
Fichier : tests_translations.py
Projet : SMARTOPS (Core Application)
Application : accounts
Description : Écrans et messages des droits (chantier « Permissions ») traduits en FR / NL / EN : fiche
              utilisateur, rôles, page 403, refus d'activation d'un profil technicien, noms des permissions.
"""

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from accounts.models import CustomUser
from maintenance.models import Technician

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
