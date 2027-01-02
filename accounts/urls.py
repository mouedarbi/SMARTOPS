"""
Fichier : urls.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Routage pour la gestion des utilisateurs, de leurs droits temporaires et des rôles (groupes).
"""

from django.urls import path
from . import views

urlpatterns = [
    path('profile/', views.my_profile, name='my_profile'),
    path('users/', views.user_list, name='user_list'),
    path('users/add/', views.user_create, name='user_create'),
    path('users/<int:pk>/', views.user_detail, name='user_detail'),
    path('users/<int:pk>/edit/', views.user_edit, name='user_edit'),
    path('users/<int:pk>/password/', views.user_password, name='user_password'),
    path('users/<int:pk>/delete/', views.user_delete, name='user_delete'),
    path('users/<int:pk>/temporary/', views.temporary_grant_create, name='temporary_grant_create'),
    path('users/<int:pk>/temporary/<int:grant_pk>/revoke/', views.temporary_grant_revoke,
         name='temporary_grant_revoke'),
    path('groups/', views.group_list, name='group_list'),
    path('groups/add/', views.group_create, name='group_create'),
    path('groups/<int:pk>/edit/', views.group_edit, name='group_edit'),
    path('groups/<int:pk>/delete/', views.group_delete, name='group_delete'),
]
