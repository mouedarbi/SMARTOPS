"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Chantiers dans l'administration Django (lecture et recherche).
"""

from django.contrib import admin

from .models import Chantier, ChantierDocument


@admin.register(Chantier)
class ChantierAdmin(admin.ModelAdmin):
    list_display = ('reference', 'name', 'client', 'building', 'status', 'bosec', 'created_at')
    list_filter = ('status', 'bosec')
    search_fields = ('reference', 'name', 'client__name', 'building__name')


@admin.register(ChantierDocument)
class ChantierDocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'chantier', 'uploaded_at', 'uploaded_by')
