"""
Fichier : urls.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Routage pour le module de maintenance dans l'admin custom.
"""

from django.urls import path
from . import ticket_type_views, views

urlpatterns = [
    # Tickets
    path('tickets/', views.ticket_list, name='ticket_list'),
    path('tickets/<int:pk>/', views.ticket_detail, name='ticket_detail'),
    path('tickets/<int:pk>/edit/', views.ticket_update, name='ticket_update'),
    path('tickets/<int:pk>/reassign/', views.ticket_reassign, name='ticket_reassign'),
    path('tickets/<int:pk>/cancel/', views.ticket_cancel, name='ticket_cancel'),
    path('tickets/<int:pk>/delete/', views.ticket_delete, name='ticket_delete'),
    path('tickets/add/', views.ticket_create, name='ticket_create'),
    
    # Techniciens
    path('technicians/', views.technician_list, name='technician_list'),
    path('technicians/<int:pk>/', views.technician_detail, name='technician_detail'),
    
    # Calendrier
    path('calendar/', views.maintenance_calendar, name='maintenance_calendar'),

    # Paramètres : types d'intervention
    path('types-intervention/', ticket_type_views.ticket_type_list, name='ticket_type_list'),
    path('types-intervention/ajouter/', ticket_type_views.ticket_type_create, name='ticket_type_create'),
    path('types-intervention/<int:pk>/', ticket_type_views.ticket_type_edit, name='ticket_type_edit'),
    path('types-intervention/<int:pk>/supprimer/', ticket_type_views.ticket_type_delete, name='ticket_type_delete'),
    path('api/events/', views.api_events, name='api_events'),
    path('api/buildings/', views.api_get_buildings, name='api_get_buildings'),
    path('api/equipments/', views.api_get_equipments, name='api_get_equipments'),
]
