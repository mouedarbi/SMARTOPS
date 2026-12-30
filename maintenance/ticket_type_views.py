"""
Fichier : ticket_type_views.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Paramètres : types d'intervention (liste, ajout, modification, suppression d'un type inutilisé).
"""

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts import permissions as perms
from accounts.permissions import require_permission

from .forms import TicketTypeForm
from .models import MaintenanceTicket, TicketType


def _usage():
    """Nombre de tickets par code de type."""
    rows = MaintenanceTicket.objects.values('type').annotate(n=Count('pk'))
    return {row['type']: row['n'] for row in rows}


@require_permission(perms.TICKET_TYPE_VIEW)
def ticket_type_list(request):
    usage = _usage()
    types = list(TicketType.objects.all())
    for ticket_type in types:
        ticket_type.ticket_count = usage.get(ticket_type.code, 0)
    return render(request, 'maintenance/ticket_type_list.html', {'types': types})


@require_permission(perms.TICKET_TYPE_ADD, perms.TICKET_TYPE_VIEW)
def ticket_type_create(request):
    return _ticket_type_form(request, None)


@require_permission(perms.TICKET_TYPE_CHANGE, perms.TICKET_TYPE_VIEW)
def ticket_type_edit(request, pk):
    return _ticket_type_form(request, get_object_or_404(TicketType, pk=pk))


def _ticket_type_form(request, ticket_type):
    """Ajout (ticket_type = None) ou modification d'un type d'intervention."""
    form = TicketTypeForm(request.POST or None, instance=ticket_type)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        messages.success(request, _("Type d'intervention « %(label)s » enregistré.") % {'label': saved.label})
        return redirect('ticket_type_list')
    return render(request, 'maintenance/ticket_type_form.html', {'form': form, 'ticket_type': ticket_type})


@require_permission(perms.TICKET_TYPE_DELETE, perms.TICKET_TYPE_VIEW)
@require_POST
def ticket_type_delete(request, pk):
    ticket_type = get_object_or_404(TicketType, pk=pk)
    if ticket_type.module:
        messages.error(request, _("Ce type est créé par un module : désactivez-le plutôt."))
    elif ticket_type.is_used:
        messages.error(request, _("Des interventions ont ce type : il reste comme preuve, désactivez-le plutôt."))
    else:
        label = ticket_type.label
        ticket_type.delete()
        messages.success(request, _("Type d'intervention « %(label)s » supprimé.") % {'label': label})
    return redirect('ticket_type_list')
