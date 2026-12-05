"""
Fichier : urls.py
Projet : SMARTOPS (Core Application)
Application : technician
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Routes de l'application web mobile des techniciens.
"""

from django.urls import path
from . import views

urlpatterns = [
    path('', views.technician_root, name='technician_root'),
    path('login/', views.technician_login, name='technician_login'),
    path('logout/', views.technician_logout, name='technician_logout'),
    path('dashboard/', views.technician_dashboard, name='technician_dashboard'),
    path('history/', views.technician_history, name='technician_history'),
    path('profile/', views.technician_profile, name='technician_profile'),
    path('ticket/<int:pk>/', views.technician_ticket_detail, name='technician_ticket_detail'),
    path('ticket/<int:pk>/start/', views.start_intervention, name='start_intervention'),
    path('ticket/<int:pk>/stop/', views.stop_intervention, name='stop_intervention'),
    path('ticket/<int:pk>/pause/', views.pause_intervention, name='pause_intervention'),
]
