"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Journal d'activité dans l'administration Django : page de django-auditlog, en lecture seule, sans sa
              navigation par date.
"""

from auditlog.admin import LogEntryAdmin
from django.contrib import admin

from activity.models import ActivityEntry

admin.site.unregister(ActivityEntry)  # enregistré par auditlog.admin


@admin.register(ActivityEntry)
class ActivityEntryAdmin(LogEntryAdmin):
    # La navigation par date échoue sous MySQL sans les tables de fuseaux horaires, absentes par défaut.
    date_hierarchy = None
