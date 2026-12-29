"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : licensing
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Modèle pour la gestion des plugins premium installés. 
              Enregistre les métadonnées et les clés de licence activées.
"""

from django.db import models
from django.utils.translation import gettext_lazy as _
import hashlib

class Plugin(models.Model):
    """
    Représente un module premium enregistré et/ou activé localement.
    """
    slug = models.SlugField(
        unique=True, 
        help_text="Identifiant technique unique (ex: smartops-billing)"
    )
    python_path = models.CharField(
        max_length=255, 
        blank=True, 
        help_text="Le chemin d'importation Python (ex: smartops_plugin_demo)"
    )
    priority = models.IntegerField(
        default=100, 
        help_text="Ordre de chargement dans INSTALLED_APPS (le plus petit en premier)"
    )
    name = models.CharField(max_length=255, verbose_name="Nom du Plugin")
    version = models.CharField(max_length=50, blank=True, verbose_name="Version Installée")
    license_key = models.CharField(
        max_length=255, 
        blank=True, 
        help_text="Clé de licence (UUID) utilisée pour ce module"
    )
    is_active = models.BooleanField(default=False, verbose_name="Statut d'Activation")
    # Droplet du module sur le tableau de bord du Core : affiché ou masqué (Paramètres > Modules).
    show_on_dashboard = models.BooleanField(default=True, db_default=True, verbose_name=_("Droplet sur le tableau de bord"))
    # Choix de l'administrateur droplet par droplet : {clé du droplet: affiché}. Sans choix : `default` du droplet.
    dashboard_droplets = models.JSONField(default=dict, blank=True, null=True, verbose_name=_("Droplets affichés"))
    installed_at = models.DateTimeField(auto_now_add=True, verbose_name="Date d'Installation")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Dernière Mise à Jour")

    class Meta:
        verbose_name = "Module Premium"
        verbose_name_plural = "Modules Premium"
        permissions = [
            ('install_module', _("Peut installer un module")),
            ('uninstall_module', _("Peut désinstaller un module")),
            ('activate_license', _("Peut activer une clé de licence")),
            ('sync_portal', _("Peut synchroniser avec le Portail SMARTOPS")),
        ]

    def __str__(self):
        return f"{self.name} ({self.slug}) - {'Actif' if self.is_active else 'Inactif'}"

    def droplet_shown(self, key, default=True):
        """Droplet `key` du module affiché sur le tableau de bord (module affiché, puis choix ou défaut du droplet)."""
        if not self.show_on_dashboard:
            return False
        return bool((self.dashboard_droplets or {}).get(key, default))

    @staticmethod
    def hash_key(key):
        """
        Méthode pour hacher la clé avant stockage local par sécurité.
        """
        return hashlib.sha256(key.encode()).hexdigest()
