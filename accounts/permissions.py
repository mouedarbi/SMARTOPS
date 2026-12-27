"""
Fichier : permissions.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Permissions Django du Core, sous la forme « app_label.codename ». C'est le seul endroit
              où une permission est écrite en toutes lettres : vues, API et gabarits passent par ces
              constantes. Les permissions métier (hors ajout, modification, suppression, consultation)
              sont déclarées dans le `Meta.permissions` du modèle qui les porte.
"""

# --- Comptes utilisateurs (accounts.CustomUser) ---
USER_VIEW = 'accounts.view_customuser'
USER_ADD = 'accounts.add_customuser'
USER_CHANGE = 'accounts.change_customuser'
USER_DELETE = 'accounts.delete_customuser'  # suppression logique
MANAGE_USER_PERMISSIONS = 'accounts.manage_user_permissions'  # métier : attribuer groupes et permissions
MANAGE_GROUPS = 'accounts.manage_groups'  # métier : créer et modifier les rôles (groupes)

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


def all_permissions():
    """Toutes les constantes de permission de ce module (chaînes « app_label.codename »)."""
    return sorted(value for name, value in globals().items()
                  if name.isupper() and isinstance(value, str) and '.' in value)
