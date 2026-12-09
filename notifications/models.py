"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : notifications
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Notification affichée à un utilisateur dans l'application (cloche et bulle en haut à droite).
              Créée par le Core ou par un module via notifications.interne.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    kind = models.CharField(max_length=50, blank=True, help_text=_("Genre, ex. : commentaire."))
    module = models.CharField(max_length=50, blank=True, help_text=_("Module qui l'a créée (vide : Core)."))
    title = models.CharField(max_length=255, verbose_name=_("Titre"))
    body = models.TextField(blank=True, verbose_name=_("Texte"))
    url = models.CharField(max_length=500, blank=True, verbose_name=_("Lien"))
    image_url = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-pk']
        indexes = [models.Index(fields=['user', 'read_at'], name='notif_user_read')]
        verbose_name = _("Notification")

    def __str__(self):
        return self.title
