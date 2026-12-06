"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Configuration de l'interface d'administration pour la maintenance.
"""

from django.contrib import admin
from .models import Technician, MaintenanceTicket, InterventionPhoto

@admin.register(Technician)
class TechnicianAdmin(admin.ModelAdmin):
    """
    Gestion des techniciens.
    """
    list_display = ('get_full_name', 'get_email', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email')

    def get_full_name(self, obj):
        """Nom complet du technicien, ou son identifiant."""
        return obj.user.get_full_name() or obj.user.username
    get_full_name.short_description = "Nom Complet"

    def get_email(self, obj):
        """Adresse e-mail du technicien."""
        return obj.user.email
    get_email.short_description = "Email"


class InterventionPhotoInline(admin.TabularInline):
    """Photos d'une intervention, affichées dans la fiche du ticket."""
    model = InterventionPhoto
    extra = 0
    fields = ('image', 'phase', 'caption', 'uploaded_by', 'uploaded_at')
    readonly_fields = ('uploaded_at',)


@admin.register(InterventionPhoto)
class InterventionPhotoAdmin(admin.ModelAdmin):
    """Administration des photos d'intervention."""
    list_display = ('id', 'ticket', 'phase', 'caption', 'uploaded_by', 'uploaded_at')
    list_filter = ('phase',)
    search_fields = ('ticket__id', 'caption')
    readonly_fields = ('uploaded_at',)


@admin.register(MaintenanceTicket)
class MaintenanceTicketAdmin(admin.ModelAdmin):
    """
    Gestion des tickets de maintenance.
    """
    list_display = ('id', 'equipment', 'technician', 'type', 'status', 'planned_start')
    list_filter = ('status', 'type', 'technician')
    search_fields = ('equipment__name', 'building__name', 'description', 'id')
    readonly_fields = ('event', 'created_at', 'updated_at')
    inlines = [InterventionPhotoInline]

    def has_delete_permission(self, request, obj=None):
        """Suppression d'une intervention non démarrée ou annulée seulement."""
        if obj is not None and not obj.is_deletable:
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        """Pas de suppression en masse : elle ne vérifierait pas le statut de chaque intervention."""
        actions = super().get_actions(request)
        actions.pop('delete_selected', None)
        return actions

    fieldsets = (
        ('Informations Générales', {
            'fields': ('equipment', 'technician', 'type', 'status')
        }),
        ('Planification', {
            'fields': ('planned_start', 'planned_end', 'event')
        }),
        ('Détails & Travail effectué', {
            'fields': ('description', 'intervention_report')
        }),
        ('Données Terrain (Réel)', {
            'fields': ('effective_start', 'effective_end', 'start_latitude', 'start_longitude'),
            'classes': ('collapse',)
        }),
        ('Métadonnées', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
