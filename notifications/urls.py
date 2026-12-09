from django.urls import path

from . import views

urlpatterns = [
    path('fil/', views.feed, name='notifications_feed'),
    path('lu/', views.mark_read, name='notifications_read'),
]
