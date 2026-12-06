"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Chantiers dans l'administration Django (lecture et recherche).
"""

from django.contrib import admin

from .models import Chantier, ChantierDocument, FirestopSystem, Position, StandardText, SystemDocument, Zone


@admin.register(Chantier)
class ChantierAdmin(admin.ModelAdmin):
    list_display = ('reference', 'name', 'client', 'building', 'status', 'bosec', 'created_at')
    list_filter = ('status', 'bosec')
    search_fields = ('reference', 'name', 'client__name', 'building__name')


@admin.register(ChantierDocument)
class ChantierDocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'chantier', 'uploaded_at', 'uploaded_by')


@admin.register(FirestopSystem)
class FirestopSystemAdmin(admin.ModelAdmin):
    list_display = ('manufacturer', 'name', 'variant', 'category', 'is_active')
    list_filter = ('category', 'is_active')
    search_fields = ('manufacturer', 'name', 'variant', 'eta_reference')


@admin.register(SystemDocument)
class SystemDocumentAdmin(admin.ModelAdmin):
    list_display = ('system', 'kind', 'title', 'valid_from', 'uploaded_at')
    list_filter = ('kind',)


class PositionInline(admin.TabularInline):
    model = Position
    extra = 0


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ('chantier', 'number', 'level', 'room')
    inlines = [PositionInline]


admin.site.register(StandardText)
