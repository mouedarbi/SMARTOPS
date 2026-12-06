"""
Fichier : urls.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Routes des écrans des chantiers.
"""

from django.urls import path

from . import views

urlpatterns = [
    path('', views.chantier_list, name='chantier_list'),
    path('new/', views.chantier_create, name='chantier_create'),
    path('<int:pk>/', views.chantier_detail, name='chantier_detail'),
    path('<int:pk>/edit/', views.chantier_update, name='chantier_update'),
    path('<int:pk>/status/<str:action>/', views.chantier_status, name='chantier_status'),
    path('<int:pk>/documents/add/', views.chantier_document_add, name='chantier_document_add'),
    # Relevé : zones et positions
    path('<int:pk>/zones/add/', views.zone_add, name='zone_add'),
    path('zones/<int:pk>/edit/', views.zone_update, name='zone_update'),
    path('zones/<int:pk>/delete/', views.zone_delete, name='zone_delete'),
    path('zones/<int:pk>/positions/add/', views.position_add, name='position_add'),
    path('positions/<int:pk>/edit/', views.position_update, name='position_update'),
    path('positions/<int:pk>/delete/', views.position_delete, name='position_delete'),
    path('textes-types/', views.standard_text_list, name='standard_text_list'),
    path('textes-types/<int:pk>/toggle/', views.standard_text_toggle, name='standard_text_toggle'),
    # Catalogue des systèmes coupe-feu
    path('catalogue/', views.system_list, name='system_list'),
    path('catalogue/new/', views.system_create, name='system_create'),
    path('catalogue/<int:pk>/', views.system_detail, name='system_detail'),
    path('catalogue/<int:pk>/edit/', views.system_update, name='system_update'),
    path('catalogue/<int:pk>/archive/', views.system_archive, {'action': 'archive'}, name='system_archive'),
    path('catalogue/<int:pk>/restore/', views.system_archive, {'action': 'restore'}, name='system_restore'),
    path('catalogue/<int:pk>/documents/add/', views.system_document_add, name='system_document_add'),
]
