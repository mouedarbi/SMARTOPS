"""
Fichier : urls.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Routage du journal d'activité.
"""

from django.urls import path

from . import views

urlpatterns = [
    path('', views.activity_log, name='activity_log'),
]
