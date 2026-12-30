"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : system
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Vues pour la gestion de la configuration système, sous permissions Django.
"""

import json

from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.utils.translation import gettext as _
from .models import SystemConfiguration
from .forms import SystemConfigurationForm
from inventory.models import Equipment, Building, Client
from maintenance.models import MaintenanceTicket
from accounts import permissions as perms
from accounts.permissions import has_permissions, require_permission, technician_portal_redirect

# Compteurs du tableau de bord : chacun n'est calculé et montré qu'avec le droit de lire ce qu'il compte.
DASHBOARD_STATS = (
    ('tickets_count', perms.TICKET_VIEW, lambda: MaintenanceTicket.objects.count()),
    ('equipment_count', perms.EQUIPMENT_VIEW, lambda: Equipment.objects.count()),
    ('buildings_count', perms.BUILDING_VIEW, lambda: Building.objects.count()),
    ('clients_count', perms.CLIENT_VIEW, lambda: Client.objects.filter(status='client').count()),
)


@technician_portal_redirect
@require_permission(perms.DASHBOARD_VIEW)
def dashboard_view(request):
    """
    Vue principale du tableau de bord.
    """
    config = SystemConfiguration.get_instance()
    user = request.user
    
    # Installation non personnalisée : qui peut modifier la configuration y est envoyé ; les autres sont prévenus.
    unconfigured = config.company_name == 'Nouvelle Installation SMARTOPS' or not config.company_name
    if unconfigured and has_permissions(user, (perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE)):
        messages.info(request, _("Bienvenue ! Veuillez personnaliser le nom de votre société pour déverrouiller le système."))
        return redirect('system_config')

    stats = {key: count() for key, permission, count in DASHBOARD_STATS if has_permissions(user, (permission,))}

    # Activité récente (10 derniers tickets)
    recent_tickets = (MaintenanceTicket.objects.all().order_by('-created_at')[:10]
                      if has_permissions(user, (perms.TICKET_VIEW,)) else MaintenanceTicket.objects.none())

    context = {
        'config': config,
        'unconfigured': unconfigured,
        'page_title': "Tableau de Bord",
        'stats': stats,
        'recent_tickets': recent_tickets,
    }
    return render(request, 'system/dashboard.html', context)

@require_permission(perms.DASHBOARD_LAYOUT_CHANGE)
@require_POST
def dashboard_layout_view(request):
    """Enregistre la disposition du tableau de bord (JSON du glisser-déposer), la même pour tout le monde."""
    from plugins_system.templatetags.module_hooks import clean_layout
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'ok': False}, status=400)
    config = SystemConfiguration.get_instance()
    layout = clean_layout(data)
    config.dashboard_layout = layout if layout['rows'] else {}
    config.save(update_fields=['dashboard_layout'])
    return JsonResponse({'ok': True})

@require_permission(GET=(perms.SYSTEM_CONFIG_VIEW,), POST=(perms.SYSTEM_CONFIG_VIEW, perms.SYSTEM_CONFIG_CHANGE))
def system_config_view(request):
    """
    Vue unique pour visualiser et modifier la configuration du système.
    Elle assure la récupération de l'unique instance de configuration.
    Sans system.change_systemconfiguration, le formulaire est en lecture seule.
    """
    config = SystemConfiguration.get_instance()
    can_change = has_permissions(request.user, (perms.SYSTEM_CONFIG_CHANGE,))
    
    if request.method == 'POST':
        form = SystemConfigurationForm(request.POST, request.FILES, instance=config)
        if form.is_valid():
            form.save()
            messages.success(request, _("Les paramètres système ont été mis à jour avec succès."))
            return redirect('system_config')
        else:
            error_msgs = []
            for field, errors in form.errors.items():
                field_label = form.fields[field].label if field in form.fields else field
                for error in errors:
                    error_msgs.append(f"'{field_label}' : {error}")
            detailed_error = " | ".join(error_msgs)
            messages.error(request, _("Une erreur est survenue lors de la mise à jour : %(error)s") % {'error': detailed_error})
    else:
        form = SystemConfigurationForm(instance=config)
        if not can_change:
            for field in form.fields.values():
                field.disabled = True
        
    context = {
        'config': config, # Nécessaire pour l'UUID dans la sidebar
        'form': form,
        'page_title': "Paramètres du Système"
    }
    return render(request, 'system/config_detail.html', context)
