"""
Fichier : permissions.py
Projet : SMARTOPS (Core Application)
Application : api
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Permissions DRF basées sur les rôles SMARTOPS.
"""

from rest_framework.permissions import BasePermission


class IsAdminOrManager(BasePermission):
    """Accès réservé aux administrateurs et gestionnaires."""

    def has_permission(self, request, view):
        """Accès réservé aux administrateurs et gestionnaires connectés."""
        return request.user.is_authenticated and request.user.role in ('admin', 'manager')


class IsAdminOnly(BasePermission):
    """Accès réservé aux administrateurs."""

    def has_permission(self, request, view):
        """Accès réservé aux administrateurs connectés."""
        return request.user.is_authenticated and request.user.role == 'admin'


class IsTechnicianOwner(BasePermission):
    """
    Un technicien ne peut accéder qu'à ses propres tickets.
    Les managers et admins ont un accès complet.
    """

    def has_object_permission(self, request, view, obj):
        """
        Administrateurs et gestionnaires : tout ticket ;
        technicien : seulement les tickets qui lui sont affectés.
        """
        if request.user.role in ('admin', 'manager'):
            return True
        try:
            technician = request.user.technician_profile
            return obj.technician == technician or obj.members.filter(technician=technician).exists()
        except Exception:
            return False
