"""
Fichier : permissions.py
Projet : SMARTOPS (Core Application)
Application : api
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Permissions DRF fondées sur les permissions Django (chantier « Permissions », phase 8). Chaque vue
              déclare ce qu'elle exige, action par action ; un compte inactif ou supprimé est toujours refusé.
"""

from rest_framework.permissions import BasePermission

from accounts import permissions as perms
from accounts.permissions import has_permissions, has_technician_portal


def model_action_permissions(view, add, change, delete, archive=False):
    """Permissions par action d'une ressource : lire = view ; écrire = le droit d'écriture plus la lecture
    de l'élément que la réponse renvoie (règle des écrans, Q1)."""
    actions = {'list': (view,), 'retrieve': (view,), 'metadata': (view,), 'create': (add, view),
               'update': (change, view), 'partial_update': (change, view), 'destroy': (delete, view)}
    if archive:
        actions.update({'archive': (change, view), 'restore': (change, view)})
    return actions


def declared(action_permissions):
    """`required_permissions` d'une vue : toutes les permissions citées, lues par le méta-test."""
    return tuple(sorted({p for values in action_permissions.values() for p in values}))


class ActivePermissions(BasePermission):
    """
    Permissions Django exigées par l'action en cours (`view.action_permissions`, vide = tout compte connecté).
    Action non déclarée : refusée. Compte inactif ou supprimé : refusé.
    """

    def has_permission(self, request, view):
        required = view.action_permissions.get(getattr(view, 'action', None) or request.method.lower())
        return (required is not None and request.user.is_authenticated
                and has_permissions(request.user, required))


class LoginOnly(ActivePermissions):
    """Tout compte connecté, actif et non supprimé (vues en libre-service : `required_permissions = ()`)."""

    def has_permission(self, request, view):
        return request.user.is_authenticated and has_permissions(request.user, ())


class FieldActionPermission(BasePermission):
    """
    Actions terrain sur un ticket (démarrer, arrêter, ajouter une photo) : l'intervenant terrain du ticket (règle de
    l'interface terrain), ou qui a le droit de l'action (`view.field_action_permissions`, D3). Lire les photos suit
    la visibilité du ticket.
    """

    def has_object_permission(self, request, view, obj):
        if request.method == 'GET' or view.action not in view.field_action_permissions:
            return True
        user = request.user
        technician = getattr(user, 'technician_profile', None) if has_technician_portal(user) else None
        if technician is not None and (obj.technician_id == technician.pk
                                       or obj.members.filter(technician=technician).exists()):
            return True
        return has_permissions(user, (view.field_action_permissions[view.action],))


TICKET_ACTION_PERMISSIONS = {
    'list': (), 'retrieve': (), 'metadata': (), 'start': (), 'stop': (), 'photos': (),
    'create': (perms.TICKET_ADD, perms.TICKET_VIEW),
    'update': (perms.TICKET_CHANGE, perms.TICKET_VIEW), 'partial_update': (perms.TICKET_CHANGE, perms.TICKET_VIEW),
    'destroy': (perms.TICKET_DELETE, perms.TICKET_VIEW),
}
