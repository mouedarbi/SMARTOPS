"""
Fichier : permissions.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.3
Description : Permissions Django du Core, sous la forme « app_label.codename ». C'est le seul endroit
              où une permission est écrite en toutes lettres : vues, API et gabarits passent par ces
              constantes. Les permissions métier (hors ajout, modification, suppression, consultation)
              sont déclarées dans le `Meta.permissions` du modèle qui les porte.
"""

from functools import wraps

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.core.exceptions import ImproperlyConfigured, PermissionDenied

# --- Comptes utilisateurs (accounts.CustomUser) ---
USER_VIEW = 'accounts.view_customuser'
USER_ADD = 'accounts.add_customuser'
USER_CHANGE = 'accounts.change_customuser'
USER_DELETE = 'accounts.delete_customuser'  # suppression logique
MANAGE_USER_PERMISSIONS = 'accounts.manage_user_permissions'  # métier : attribuer groupes et permissions
MANAGE_GROUPS = 'accounts.manage_groups'  # métier : créer et modifier les rôles (groupes)
PERMISSION_CHANGE_VIEW = 'accounts.view_permissionchange'  # historique des droits
TEMPORARY_GRANT_VIEW = 'accounts.view_temporarygrant'  # droits temporaires

# --- Groupes Django (auth.Group) : les rôles ---
GROUP_VIEW = 'auth.view_group'
GROUP_CHANGE = 'auth.change_group'

# --- Journal d'activité (activity.ActivityEntry) ---
ACTIVITY_VIEW = 'activity.view_activityentry'

# --- Système (system.SystemConfiguration) ---
DASHBOARD_VIEW = 'system.view_dashboard'  # métier
DASHBOARD_LAYOUT_CHANGE = 'system.change_dashboard_layout'  # métier
SYSTEM_CONFIG_VIEW = 'system.view_systemconfiguration'
SYSTEM_CONFIG_CHANGE = 'system.change_systemconfiguration'

# --- Modules et licences (licensing.Plugin) ---
PLUGIN_VIEW = 'licensing.view_plugin'
PLUGIN_CHANGE = 'licensing.change_plugin'
MODULE_INSTALL = 'licensing.install_module'  # métier
MODULE_UNINSTALL = 'licensing.uninstall_module'  # métier
LICENSE_ACTIVATE = 'licensing.activate_license'  # métier
PORTAL_SYNC = 'licensing.sync_portal'  # métier

# --- Référentiel (inventory) ---
CLIENT_VIEW = 'inventory.view_client'
CLIENT_ADD = 'inventory.add_client'
CLIENT_CHANGE = 'inventory.change_client'
CLIENT_DELETE = 'inventory.delete_client'
BUILDING_VIEW = 'inventory.view_building'
BUILDING_ADD = 'inventory.add_building'
BUILDING_CHANGE = 'inventory.change_building'
BUILDING_DELETE = 'inventory.delete_building'
EQUIPMENT_VIEW = 'inventory.view_equipment'
EQUIPMENT_ADD = 'inventory.add_equipment'
EQUIPMENT_CHANGE = 'inventory.change_equipment'
EQUIPMENT_DELETE = 'inventory.delete_equipment'
EQUIPMENT_TYPE_VIEW = 'inventory.view_equipmenttype'
EQUIPMENT_TYPE_ADD = 'inventory.add_equipmenttype'
EQUIPMENT_TYPE_CHANGE = 'inventory.change_equipmenttype'
EQUIPMENT_TYPE_DELETE = 'inventory.delete_equipmenttype'
EQUIPMENT_TYPE_FIELD_ADD = 'inventory.add_equipmenttypefield'

# --- Maintenance ---
TICKET_VIEW = 'maintenance.view_maintenanceticket'  # tous les tickets ; sans elle, ses tickets seulement
TICKET_ADD = 'maintenance.add_maintenanceticket'
TICKET_CHANGE = 'maintenance.change_maintenanceticket'  # y compris annuler, agir sur le ticket d'un autre
TICKET_DELETE = 'maintenance.delete_maintenanceticket'  # aucun groupe par défaut : superutilisateur seul
TICKET_ASSIGN = 'maintenance.assign_ticket'  # métier
TICKET_CLOSE = 'maintenance.close_ticket'  # métier
TECHNICIAN_VIEW = 'maintenance.view_technician'
TECHNICIAN_CHANGE = 'maintenance.change_technician'
TECHNICIAN_PORTAL_ACCESS = 'maintenance.access_technician_portal'  # métier
TICKET_TYPE_VIEW = 'maintenance.view_tickettype'
TICKET_TYPE_ADD = 'maintenance.add_tickettype'
TICKET_TYPE_CHANGE = 'maintenance.change_tickettype'
TICKET_TYPE_DELETE = 'maintenance.delete_tickettype'
PHOTO_ADD = 'maintenance.add_interventionphoto'
PHOTO_DELETE = 'maintenance.delete_interventionphoto'

# Réservées au superutilisateur : jamais accordées, ni à un rôle, ni à un utilisateur, ni temporairement.
SUPERUSER_ONLY = frozenset({TICKET_DELETE})
# Utilisée par la seule administration Django (les écrans des rôles exigent manage_groups) : non proposée.
DJANGO_ADMIN_ONLY = frozenset({GROUP_CHANGE})

# Permissions métier déclarées dans un `Meta.permissions` : (constante, modèle porteur « app_label.Model »).
BUSINESS_PERMISSIONS = (
    (MANAGE_USER_PERMISSIONS, 'accounts.CustomUser'),
    (MANAGE_GROUPS, 'accounts.CustomUser'),
    (DASHBOARD_VIEW, 'system.SystemConfiguration'),
    (DASHBOARD_LAYOUT_CHANGE, 'system.SystemConfiguration'),
    (MODULE_INSTALL, 'licensing.Plugin'),
    (MODULE_UNINSTALL, 'licensing.Plugin'),
    (LICENSE_ACTIVATE, 'licensing.Plugin'),
    (PORTAL_SYNC, 'licensing.Plugin'),
    (TICKET_ASSIGN, 'maintenance.MaintenanceTicket'),
    (TICKET_CLOSE, 'maintenance.MaintenanceTicket'),
    (TECHNICIAN_PORTAL_ACCESS, 'maintenance.Technician'),
)


# --- Groupes par défaut (rôles) ---
GROUP_ADMINISTRATOR = 'Administrateur'
GROUP_MANAGER = 'Gestionnaire'
GROUP_TECHNICIAN = 'Technicien'
# Rôle de l'application mobile ↔ groupe par défaut : création des comptes (create_user(role=...)) et calcul de
# CustomUser.role (décision F2). Les rôles par défaut gardent donc leur nom (E2).
ROLE_GROUPS = {'admin': GROUP_ADMINISTRATOR, 'manager': GROUP_MANAGER, 'technician': GROUP_TECHNICIAN}

# Matrice validée (INVENTAIRE.md § 8.2, décisions D2, D4, D12 revue en phase 4) : elle reproduit le comportement
# des rôles. Le Technicien n'a pas view_tickettype : elle lui ouvrirait la page de gestion des types
# d'intervention ; la liste des types de l'API mobile reste ouverte à tout utilisateur connecté (migration 0011).
# `delete_maintenanceticket` n'est dans aucun groupe : superutilisateur seul (D4).
_MANAGER_PERMISSIONS = (
    DASHBOARD_VIEW, SYSTEM_CONFIG_VIEW, SYSTEM_CONFIG_CHANGE,
    CLIENT_VIEW, CLIENT_ADD, CLIENT_CHANGE, CLIENT_DELETE,
    BUILDING_VIEW, BUILDING_ADD, BUILDING_CHANGE, BUILDING_DELETE,
    EQUIPMENT_VIEW, EQUIPMENT_ADD, EQUIPMENT_CHANGE, EQUIPMENT_DELETE,
    EQUIPMENT_TYPE_VIEW, EQUIPMENT_TYPE_ADD, EQUIPMENT_TYPE_CHANGE, EQUIPMENT_TYPE_DELETE, EQUIPMENT_TYPE_FIELD_ADD,
    TICKET_VIEW, TICKET_ADD, TICKET_CHANGE, TICKET_ASSIGN, TICKET_CLOSE,
    TECHNICIAN_VIEW, TECHNICIAN_CHANGE,
    TICKET_TYPE_VIEW, TICKET_TYPE_ADD, TICKET_TYPE_CHANGE, TICKET_TYPE_DELETE,
    PHOTO_ADD, PHOTO_DELETE,
)
_ADMINISTRATOR_ONLY_PERMISSIONS = (
    USER_VIEW, USER_ADD, USER_CHANGE, USER_DELETE, MANAGE_USER_PERMISSIONS, MANAGE_GROUPS,
    DASHBOARD_LAYOUT_CHANGE,
    PLUGIN_VIEW, PLUGIN_CHANGE, MODULE_INSTALL, MODULE_UNINSTALL, LICENSE_ACTIVATE, PORTAL_SYNC,
    # L'Administrateur attribue le rôle technicien : il doit posséder ce que ce rôle donne (règle anti-escalade
    # « on n'accorde que ce qu'on possède », sans exception). Migration accounts 0010.
    TECHNICIAN_PORTAL_ACCESS,
    # Lecture des rôles, de l'historique et des droits temporaires (écrans de la phase 10, E3). Migration 0013.
    GROUP_VIEW, PERMISSION_CHANGE_VIEW, TEMPORARY_GRANT_VIEW,
    ACTIVITY_VIEW,  # Migration 0017.
)
DEFAULT_GROUP_PERMISSIONS = {
    GROUP_ADMINISTRATOR: frozenset(_MANAGER_PERMISSIONS + _ADMINISTRATOR_ONLY_PERMISSIONS),
    GROUP_MANAGER: frozenset(_MANAGER_PERMISSIONS),
    GROUP_TECHNICIAN: frozenset((TECHNICIAN_PORTAL_ACCESS,)),
}

def all_permissions():
    """Toutes les constantes de permission de ce module (chaînes « app_label.codename »)."""
    return sorted(value for name, value in globals().items()
                  if name.isupper() and isinstance(value, str) and '.' in value)


# --- Contrôle d'accès des vues ---

# Méthodes HTTP qui peuvent recevoir leurs propres permissions (HEAD suit GET).
HTTP_METHODS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')


def _check_names(permissions):
    """Refuse au démarrage une permission mal écrite (« app_label.codename » attendu)."""
    for permission in permissions:
        parts = permission.split('.') if isinstance(permission, str) else []
        if len(parts) != 2 or not all(parts):
            raise ImproperlyConfigured(f"Permission invalide : {permission!r} (attendu « app_label.codename »).")


def has_permissions(user, permissions):
    """Vrai si l'utilisateur est connecté, actif, non supprimé et possède toutes les permissions."""
    if not user.is_authenticated or not user.is_active or getattr(user, 'is_deleted', False):
        return False
    return user.has_perms(permissions)


def _required_for(method, common, by_method):
    """Permissions exigées pour `method` : communes + celles de la méthode. Méthode non prévue : toutes."""
    if not by_method:
        return common
    method = 'GET' if method == 'HEAD' else method
    if method in by_method:
        return common + by_method[method]
    return common + tuple(permission for permissions in by_method.values() for permission in permissions)


def _login_redirect(request, login_url):
    return redirect_to_login(request.get_full_path(), login_url or settings.LOGIN_URL)


def require_permission(*permissions, login_url=None, **by_method):
    """
    Protège une vue par des permissions Django.
    - `require_permission(A, B)` : A et B exigées, quelle que soit la méthode.
    - `require_permission(GET=(A,), POST=(B,))` : selon la méthode (HEAD suit GET) ; une méthode non citée
      exige toutes les permissions citées. Les permissions positionnelles s'ajoutent à chaque méthode.
    Visiteur non connecté : renvoyé vers `login_url` (connexion par défaut). Connecté sans le droit, inactif ou
    supprimé : 403. La vue reçoit `required_permissions` (toutes les permissions citées), lu par le méta-test.
    """
    unknown = sorted(set(by_method) - set(HTTP_METHODS))
    if unknown:
        raise ImproperlyConfigured(f"Méthode HTTP non prise en charge : {', '.join(unknown)}.")
    by_method = {method: tuple(values) for method, values in by_method.items()}
    every = tuple(permissions) + tuple(p for values in by_method.values() for p in values)
    if not every:
        raise ImproperlyConfigured("require_permission() sans permission : utilisez login_only.")
    _check_names(every)

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return _login_redirect(request, login_url)
            if not has_permissions(request.user, _required_for(request.method, tuple(permissions), by_method)):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        wrapper.required_permissions = tuple(sorted(set(every)))
        wrapper.required_permissions_by_method = dict(by_method)
        return wrapper
    return decorator


def login_only(view=None, login_url=None):
    """
    Vue en libre-service pour tout utilisateur connecté (son profil, ses notifications), sans permission.
    Marquée `required_permissions = ()` : le méta-test la reconnaît comme volontairement ouverte.
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return _login_redirect(request, login_url)
            if getattr(request.user, 'is_deleted', False):
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        wrapper.required_permissions = ()
        return wrapper
    return decorator(view) if view is not None else decorator


def has_technician_portal(user):
    """
    Interface terrain : maintenance.access_technician_portal ET statut d'intervenant terrain, compte actif et non
    supprimé. L'Administrateur, qui possède la permission sans être intervenant terrain, n'y entre pas.
    """
    return bool(getattr(user, 'is_field_worker', False)) and has_permissions(user, (TECHNICIAN_PORTAL_ACCESS,))


def uses_technician_portal(user):
    """Aiguillage (D1) : l'utilisateur a l'interface terrain mais pas le tableau de bord de gestion."""
    return has_technician_portal(user) and not has_permissions(user, (DASHBOARD_VIEW,))


def has_any_access(user):
    """
    Vrai si le compte ouvre au moins un écran : équipe (administration Django), interface terrain, ou toute
    permission autre que l'accès à l'interface terrain, qui ne sert à rien sans le statut d'intervenant terrain.
    """
    if not user.is_active or getattr(user, 'is_deleted', False):
        return False
    return (user.is_superuser or user.is_staff or has_technician_portal(user)
            or bool(user.get_all_permissions() - {TECHNICIAN_PORTAL_ACCESS}))


def require_technician_portal(view):
    """
    Protège une vue de l'interface terrain (`has_technician_portal`). Visiteur non connecté : renvoyé vers la
    connexion terrain. Connecté sans la permission ou sans le statut d'intervenant terrain, inactif ou supprimé :
    403. Marquée `required_permissions` et `requires_field_worker`, lus par le méta-test.
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _login_redirect(request, 'technician_login')
        if not has_technician_portal(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    wrapper.required_permissions = (TECHNICIAN_PORTAL_ACCESS,)
    wrapper.requires_field_worker = True
    return wrapper


def technician_portal_redirect(view):
    """
    Aiguillage (D1) des points d'entrée de la gestion : qui a l'interface technicien sans le tableau de bord y est
    renvoyé au lieu d'un 403. À placer au-dessus de `require_permission`, dont il garde `required_permissions`.
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and uses_technician_portal(request.user):
            return redirect('technician_dashboard')
        return view(request, *args, **kwargs)
    return wrapper
