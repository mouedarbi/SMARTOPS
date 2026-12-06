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
]
