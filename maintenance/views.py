"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Vues pour la gestion de la maintenance dans l'admin custom, sous permissions Django.
"""

import datetime

from plugins_system.hooks import deletion_blockers, ticket_action_blockers
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.core.exceptions import PermissionDenied
from django.contrib import messages
from django.core.paginator import Paginator
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.translation import gettext as _
from .models import MaintenanceTicket, Technician, InterventionPhoto
from .forms import MaintenanceTicketForm, InterventionPhotoForm
from .calendars import assigned_ticket_ids, get_technician_calendar, ticket_event_bounds
from .services import FOLLOW_UP_PREFIX, local_day_range, older_late_count, tickets_to_plan
from .team import (
    FINISHED, NOT_STARTED, PAUSED, WORKING, TeamError, assigned_to, close_team_ticket, declare_end, member_minutes,
    member_state,
)
from .models import TeamMember
from accounts import permissions as perms
from accounts.permissions import has_permissions, require_permission

# Colonnes triables de la liste des interventions.
TICKET_LIST_SORTS = ('id', 'created_at', 'planned_start')

# Le formulaire d'intervention liste les clients, charge les lieux et les appareils (api_get_buildings,
# api_get_equipments) et montre le planning des techniciens (api_events) : il exige aussi le droit de les lire.
TICKET_FORM_VIEW_PERMISSIONS = (
    perms.CLIENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW, perms.TECHNICIAN_VIEW, perms.TICKET_VIEW,
)
# Actions POST de la fiche d'intervention : chacune sa permission, en plus de la lecture du ticket.
TICKET_ACTION_PERMISSIONS = {
    'add_photo': (perms.PHOTO_ADD,),
    'delete_photo': (perms.PHOTO_DELETE,),
    'declare_end': (perms.TICKET_CLOSE,),
    'close_team': (perms.TICKET_CLOSE,),
}


@require_permission(perms.TICKET_VIEW)
def ticket_list(request):
    """
    Liste des interventions en trois onglets :
    - « À planifier » (par défaut) : file des tickets qui attendent le gestionnaire ;
    - « En cours » (?tab=en-cours) : interventions démarrées et pas encore clôturées, quelle que soit leur date ;
    - « Toutes les interventions » (?tab=toutes) : tous les tickets.
    Dans chaque onglet : filtres (technicien, date, statut, lieu, client), tri par colonne (par défaut
    le dernier ticket créé en premier) et pagination.
    """
    from inventory.models import Client, Building

    tickets = MaintenanceTicket.objects.select_related(
        'equipment', 'building', 'building__client', 'technician__user'
    ).prefetch_related('members__technician__user').order_by('-planned_start')
    all_tickets = tickets

    # Tri par en-tête de colonne ; par défaut, le dernier ticket créé en premier.
    sort = request.GET.get('sort')
    sort = sort if sort in TICKET_LIST_SORTS else 'created_at'
    order = 'asc' if request.GET.get('order') == 'asc' else 'desc'

    technician_id = request.GET.get('technician') or ''
    date_filter = request.GET.get('date') or ''
    status_filter = request.GET.get('status') or ''
    building_id = request.GET.get('building') or ''
    client_id = request.GET.get('client') or ''

    if technician_id == 'none':
        tickets = tickets.filter(technician__isnull=True).exclude(pk__in=TeamMember.objects.values('ticket_id'))
    elif technician_id.isdigit():
        tickets = tickets.filter(assigned_to(int(technician_id)))
    if date_filter:
        try:
            day_start, day_end = local_day_range(datetime.date.fromisoformat(date_filter))
        except ValueError:
            date_filter = ''
        else:
            tickets = tickets.filter(planned_start__gte=day_start, planned_start__lt=day_end)
    if status_filter:
        tickets = tickets.filter(status=status_filter)
    if building_id:
        tickets = tickets.filter(building_id=building_id)
    if client_id:
        tickets = tickets.filter(building__client_id=client_id)

    filtering = any([technician_id, date_filter, status_filter, building_id, client_id])
    tab = request.GET.get('tab')
    if tab not in ('a-planifier', 'en-cours', 'toutes'):
        # Un lien filtré, trié ou paginé sans onglet vise la liste complète.
        tab = 'toutes' if filtering or request.GET.get('sort') or request.GET.get('page') else 'a-planifier'
    # Compteurs des onglets : toujours calculés sans filtre ni recherche.
    in_progress_count = all_tickets.filter(status='in_progress').count()
    to_plan_count = len(tickets_to_plan(all_tickets))

    # Filtres communs aux trois onglets ; les compteurs ci-dessus restent sans filtre.
    rows = tickets.filter(status='in_progress') if tab == 'en-cours' else tickets
    ordering = (f"{'-' if order == 'desc' else ''}{sort}", '-pk')
    if tab == 'a-planifier':
        # File calculée en Python (motif de chaque ticket) : tri appliqué à la liste.
        rows = tickets_to_plan(rows)
        rows.sort(key=lambda t: t.pk, reverse=True)
        rows.sort(key=lambda t: getattr(t, sort), reverse=(order == 'desc'))
    else:
        rows = rows.order_by(*ordering)

    paginator = Paginator(rows, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Pour préserver l'onglet, la recherche, le tri et les filtres dans les liens de pagination.
    querystring = request.GET.copy()
    querystring.pop('page', None)
    querystring['tab'] = tab
    # Pour les liens de tri : filtres actifs, sans le tri ni la page.
    sort_querystring = querystring.copy()
    sort_querystring.pop('sort', None)
    sort_querystring.pop('order', None)

    context = {
        'tickets': page_obj,
        'page_obj': page_obj,
        'querystring': querystring.urlencode(),
        'sort_querystring': sort_querystring.urlencode(),
        'sort': sort,
        'order': order,
        'filtering': filtering,
        'tab': tab,
        'to_plan_count': to_plan_count,
        'in_progress_count': in_progress_count,
        'older_late': older_late_count(all_tickets),
        'page_title': "Liste des interventions",
        'technicians': Technician.objects.select_related('user').order_by('user__first_name', 'user__last_name', 'user__username'),
        'clients': Client.objects.order_by('name'),
        'buildings': Building.objects.select_related('client').order_by('name'),
        'status_choices': MaintenanceTicket.STATUS_CHOICES,
        'filters': {
            'technician': technician_id,
            'date': date_filter,
            'status': status_filter,
            'building': building_id,
            'client': client_id,
        },
    }
    return render(request, 'maintenance/ticket_list.html', context)

@require_permission(perms.TICKET_VIEW)
def ticket_detail(request, pk):
    """
    Vue en lecture seule d'un ticket avec onglets.
    """
    ticket = get_object_or_404(MaintenanceTicket, pk=pk)

    if request.method == 'POST':
        action = request.POST.get('action')
        if not has_permissions(request.user, TICKET_ACTION_PERMISSIONS.get(action, ())):
            raise PermissionDenied

        if action == 'add_photo':
            form = InterventionPhotoForm(request.POST, request.FILES)
            if form.is_valid():
                phase = request.POST.get('phase', 'during')
                if phase not in dict(InterventionPhoto.PHASE_CHOICES):
                    phase = 'during'
                photo = form.save(commit=False)
                photo.ticket = ticket
                photo.caption = photo.caption.strip()
                photo.phase = phase
                photo.uploaded_by = request.user
                photo.save()
                messages.success(request, _("Photo ajoutée à l'intervention."))
            else:
                messages.error(request, _("Le fichier envoyé n'est pas une image valide."))

        elif action == 'delete_photo':
            photo = ticket.photos.filter(pk=request.POST.get('photo_id')).first()
            if photo:
                photo.delete()
                messages.success(request, _("Photo supprimée."))

        elif action in ('declare_end', 'close_team') and ticket.is_team:
            _team_manager_action(request, ticket, action)
            return redirect(reverse('ticket_detail', kwargs={'pk': ticket.id}) + '#equipe')

        return redirect(reverse('ticket_detail', kwargs={'pk': ticket.id}) + '#photos')

    context = {
        'ticket': ticket,
        'page_title': f"Intervention #{ticket.id}",
        'photos': ticket.photos.select_related('uploaded_by').all(),
        'timeline': _build_ticket_timeline(ticket),
        **_team_detail_context(ticket),
        # Clôturée « à replanifier » : le ticket de suite transmis au dispatching.
        'follow_up': MaintenanceTicket.objects.filter(
            description__startswith=f"{FOLLOW_UP_PREFIX}{ticket.id} ",
        ).first() if ticket.status == 'to_reschedule' else None,
    }
    return render(request, 'maintenance/ticket_detail.html', context)


def _team_manager_action(request, ticket, action):
    """Gestionnaire, intervention d'équipe : déclarer l'heure de départ d'un oubli, ou clôturer."""
    try:
        if action == 'declare_end':
            technician = Technician.objects.filter(pk=request.POST.get('technician_id')).first()
            declared = parse_datetime(request.POST.get('declared_at') or '')
            declare_end(ticket, technician, declared, request.user)
            messages.success(request, _("Heure de départ de %(name)s déclarée.") % {'name': technician})
        else:
            follow_up = close_team_ticket(
                ticket, request.POST.get('final_status'), request.POST.get('intervention_report'), user=request.user,
            )
            if follow_up:
                messages.success(request, _("Intervention clôturée, ticket de suite #%(id)s créé.") % {'id': follow_up.id})
            else:
                messages.success(request, _("Intervention #%(id)s clôturée.") % {'id': ticket.id})
    except TeamError as error:
        messages.error(request, str(error))


def _team_detail_context(ticket):
    """Fiche d'une intervention d'équipe : sessions (état, périodes, durée, retard) et commentaires."""
    if not ticket.is_team:
        return {}
    labels = {NOT_STARTED: _("Pas démarré"), WORKING: _("Au travail"), PAUSED: _("En pause"), FINISHED: _("Arrêté")}
    members = list(ticket.members.select_related('technician__user').prefetch_related('periods__ended_by'))
    for member in members:
        member.state = member_state(member)
        member.state_label = labels[member.state]
        member.minutes = member_minutes(member)
        member.duration_label = _fmt_duration(member.minutes)
        periods = list(member.periods.all())
        late = (periods[0].started_at - ticket.planned_start).total_seconds() / 60 if periods else 0
        member.late_minutes = int(late) if late >= 1 else 0
    return {
        'team_members': members,
        'team_needs_closing': ticket.status == 'in_progress' and not any(m.state in (WORKING, PAUSED) for m in members),
        'comments': ticket.comments.select_related('author'),
    }


def _build_ticket_timeline(ticket):
    """
    Reconstitue l'historique de l'intervention à partir de ses horodatages.
    Aucune table d'audit dédiée : la chronologie est dérivée des champs du ticket
    et des photos rattachées.
    """
    events = []

    if ticket.created_at:
        events.append({'at': ticket.created_at, 'icon': 'la-plus-circle', 'color': 'slate',
                       'label': _("Ticket créé"), 'detail': ticket.get_type_display()})

    if ticket.planned_start:
        events.append({'at': ticket.planned_start, 'icon': 'la-calendar-check', 'color': 'blue',
                       'label': _("Intervention planifiée"),
                       'detail': str(ticket.technician) if ticket.technician else _("Sans technicien assigné")})

    if ticket.effective_start:
        events.append({'at': ticket.effective_start, 'icon': 'la-play-circle', 'color': 'blue',
                       'label': _("Démarrage terrain"), 'detail': _("Pointage du technicien sur site")})

    for photo in ticket.photos.all():
        events.append({'at': photo.uploaded_at, 'icon': 'la-camera', 'color': 'slate',
                       'label': _("Photo ajoutée"),
                       'detail': f"{photo.get_phase_display()}"
                                 + (f" — {photo.caption}" if photo.caption else "")})

    if ticket.effective_end:
        events.append({'at': ticket.effective_end, 'icon': 'la-check-circle', 'color': 'emerald',
                       'label': _("Clôture terrain"), 'detail': ticket.get_status_display()})

    if ticket.updated_at and ticket.created_at and (ticket.updated_at - ticket.created_at).total_seconds() > 1:
        events.append({'at': ticket.updated_at, 'icon': 'la-edit', 'color': 'slate',
                       'label': _("Dernière modification de la fiche"), 'detail': ""})

    return sorted(events, key=lambda e: e['at'])


def _fmt_duration(minutes):
    """Formate une durée en minutes vers un libellé lisible (ex: '2 h 15')."""
    if minutes is None:
        return None
    minutes = int(round(minutes))
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{sign}{hours} h {mins:02d}"
    if hours:
        return f"{sign}{hours} h"
    return f"{sign}{mins} min"


@require_permission(perms.TICKET_CHANGE, *TICKET_FORM_VIEW_PERMISSIONS)
def ticket_update(request, pk):
    """
    Modification du ticket. En attente : planification complète (technicien, créneau...).
    Planifié : description seulement ; le technicien se change par « Réassigner ».
    """
    ticket = get_object_or_404(MaintenanceTicket, pk=pk)

    # Sécurité : Pas d'édition si déjà commencé/fini
    if ticket.status in ['in_progress', 'done', 'canceled', 'to_reschedule']:
        messages.warning(request, _("Cette intervention ne peut plus être modifiée car elle est déjà en cours ou clôturée."))
        return redirect('ticket_detail', pk=ticket.id)

    mode = 'description' if ticket.status == 'planned' else None
    return _ticket_edit(request, ticket, mode, _("Planification #%(id)s") % {'id': ticket.id}, _("Intervention #%(id)s reprogrammée.") % {'id': ticket.id})


@require_permission(perms.TICKET_VIEW, perms.TICKET_CHANGE)
def ticket_cancel(request, pk):
    """
    Annulation par la gestion d'un ticket pas encore démarré (ex. le client rappelle : la panne est
    résolue). Le motif, obligatoire, est enregistré comme rapport. Le ticket quitte le planning du
    technicien ; il reste dans le planning global, en « Annulé ».
    """
    ticket = get_object_or_404(MaintenanceTicket, pk=pk)
    if ticket.status not in ('pending', 'planned'):
        messages.warning(request, _("Seule une intervention pas encore démarrée peut être annulée."))
        return redirect('ticket_detail', pk=ticket.id)

    report = ''
    if request.method == 'POST':
        report = (request.POST.get('report') or '').strip()
        blockers = ticket_action_blockers(ticket, 'cancel', request.user)
        if blockers:
            for message in blockers:
                messages.error(request, message)
            return redirect('ticket_detail', pk=ticket.id)
        if report:
            ticket.status = 'canceled'
            ticket.intervention_report = report
            ticket.save()
            messages.success(request, _("Intervention #%(id)s annulée.") % {'id': ticket.id})
            return redirect('ticket_detail', pk=ticket.id)
        messages.error(request, _("Le motif de l'annulation est obligatoire."))

    return render(request, 'maintenance/ticket_cancel.html', {
        'ticket': ticket,
        'report': report,
        'page_title': _("Annulation #%(id)s") % {'id': ticket.id},
    })


@require_permission(perms.TICKET_ASSIGN, *TICKET_FORM_VIEW_PERMISSIONS)
def ticket_reassign(request, pk):
    """
    Réassignation d'un ticket « Planifié » : choix d'un autre technicien (et du créneau),
    avec son planning. Vider le technicien remet le ticket « En attente ».
    """
    ticket = get_object_or_404(MaintenanceTicket, pk=pk)
    if ticket.status != 'planned':
        messages.warning(request, _("Seule une intervention planifiée peut être réassignée."))
        return redirect('ticket_detail', pk=ticket.id)
    return _ticket_edit(request, ticket, 'reassign', _("Réassignation #%(id)s") % {'id': ticket.id}, _("Intervention #%(id)s réassignée.") % {'id': ticket.id})


def _ticket_edit(request, ticket, mode, page_title, success_message):
    """Formulaire de ticket limité aux champs de l'écran (mode), enregistré puis renvoyé à la fiche."""
    can_assign = has_permissions(request.user, (perms.TICKET_ASSIGN,))
    if request.method == 'POST':
        form = MaintenanceTicketForm(request.POST, instance=ticket, mode=mode, can_assign=can_assign)
        if form.is_valid():
            form.save()
            messages.success(request, success_message)
            if form.overlap_warning:
                messages.warning(request, form.overlap_warning)
            return redirect('ticket_detail', pk=ticket.id)
    else:
        form = MaintenanceTicketForm(instance=ticket, mode=mode, can_assign=can_assign)

    context = {
        'ticket': ticket,
        'form': form,
        'mode': mode,
        'technician_editable': 'technician' in form.fields and not form.fields['technician'].disabled,
        'page_title': page_title,
    }
    return render(request, 'maintenance/ticket_form.html', context)

@require_permission(perms.TICKET_ADD, *TICKET_FORM_VIEW_PERMISSIONS)
def ticket_create(request):
    """
    Création d'un nouveau ticket. Le technicien ou l'équipe se choisit avec le droit d'assigner.
    """
    can_assign = has_permissions(request.user, (perms.TICKET_ASSIGN,))
    if request.method == 'POST':
        form = MaintenanceTicketForm(request.POST, can_assign=can_assign)
        if form.is_valid():
            ticket = form.save()
            messages.success(request, _("Nouveau ticket #%(id)s créé avec succès.") % {'id': ticket.id})
            return redirect('ticket_list')
    else:
        form = MaintenanceTicketForm(can_assign=can_assign)
    
    context = {
        'form': form,
        'technician_editable': not form.fields['technician'].disabled,
        'page_title': _("Nouveau ticket d'intervention")
    }
    return render(request, 'maintenance/ticket_form.html', context)

@require_permission(perms.TICKET_DELETE, perms.TICKET_VIEW)
@require_POST
def ticket_delete(request, pk):
    """
    Suppression d'un ticket (aucun groupe par défaut : superutilisateur seul), seulement s'il n'a pas démarré ou
    s'il est annulé : une intervention en cours ou clôturée reste dans l'historique.
    """
    ticket = get_object_or_404(MaintenanceTicket, pk=pk)
    if not ticket.is_deletable:
        messages.error(request, _("Une intervention démarrée ou clôturée ne peut pas être supprimée : elle reste dans l'historique."))
        return redirect('ticket_detail', pk=ticket.pk)
    blockers = deletion_blockers(ticket, 'delete')
    if blockers:
        for message in blockers:
            messages.error(request, message)
        return redirect('ticket_detail', pk=ticket.pk)
    ticket_id = ticket.id
    ticket.delete()
    messages.success(request, _("Intervention #%(id)s supprimée définitivement.") % {'id': ticket_id})
    return redirect('ticket_list')

@require_permission(perms.TECHNICIAN_VIEW)
def technician_list(request):
    """
    Liste des techniciens.
    """
    technicians = Technician.objects.all()
    context = {
        'technicians': technicians,
        'active_count': technicians.filter(is_active=True).count(),
        'inactive_count': technicians.filter(is_active=False).count(),
        'page_title': "Équipe technique"
    }
    return render(request, 'maintenance/technician_list.html', context)
from .forms import MaintenanceTicketForm, TechnicianForm

# Onglets de la fiche technicien.
TECHNICIAN_TABS = ('planning', 'interventions', 'statistiques', 'profil')


@require_permission(GET=(perms.TECHNICIAN_VIEW,), POST=(perms.TECHNICIAN_VIEW, perms.TECHNICIAN_CHANGE))
def technician_detail(request, pk):
    """
    Fiche d'un technicien en onglets (?tab=) : planning (par défaut), interventions,
    statistiques et profil (compétences, disponibilité). Planning, interventions et statistiques
    montrent des interventions : sans le droit de les voir, seul le profil s'affiche.
    """
    technician = get_object_or_404(Technician, pk=pk)
    sees_tickets = has_permissions(request.user, (perms.TICKET_VIEW,))
    tabs = TECHNICIAN_TABS if sees_tickets else ('profil',)
    tab = request.GET.get('tab')
    tab = tab if tab in tabs else tabs[0]
    if request.method == 'POST':
        form = TechnicianForm(request.POST, instance=technician)
        if form.is_valid():
            form.save()
            messages.success(request, _("Profil de %(name)s mis à jour.") % {'name': technician})
            return redirect(f"{reverse('technician_detail', args=[technician.pk])}?tab=profil")
        tab = 'profil'
    else:
        form = TechnicianForm(instance=technician)

    context = {
        'technician': technician,
        'form': form,
        'tab': tab,
        'sees_tickets': sees_tickets,
        'page_title': _("Profil Technicien : %(name)s") % {'name': technician},
    }
    if sees_tickets:
        context.update(_technician_tickets_context(request, technician))
    return render(request, 'maintenance/technician_detail.html', context)


def _technician_tickets_context(request, technician):
    """Onglets planning, interventions et statistiques de la fiche technicien."""
    tickets = MaintenanceTicket.objects.filter(assigned_to(technician))
    
    # Calcul des statistiques
    total_tickets = tickets.count()
    done_tickets = tickets.filter(status='done').count()
    completion_rate = (done_tickets / total_tickets * 100) if total_tickets > 0 else 0
    
    # Calcul de la durée moyenne des interventions terminées
    avg_duration_minutes = 0
    completed_with_time = tickets.filter(status='done', effective_start__isnull=False, effective_end__isnull=False)
    if completed_with_time.exists():
        total_duration = sum([(t.effective_end - t.effective_start).total_seconds() for t in completed_with_time], 0)
        avg_duration_minutes = (total_duration / completed_with_time.count()) / 60

    # Onglet Interventions : toutes celles du technicien, la date prévue la plus récente d'abord.
    interventions = Paginator(
        tickets.select_related('equipment', 'building', 'building__client', 'technician__user')
        .order_by('-planned_start', '-pk'),
        25,
    ).get_page(request.GET.get('page'))

    return {
        'interventions': interventions,
        'events_url': f"{reverse('api_events')}?technician={technician.pk}",
        'stats': {
            'total': total_tickets,
            'done': done_tickets,
            'completion_rate': round(completion_rate, 1),
            'avg_duration': round(avg_duration_minutes, 0),
            'pending': tickets.filter(status__in=['pending', 'planned', 'in_progress']).count()
        }
    }

@require_permission(perms.TICKET_VIEW, perms.TECHNICIAN_VIEW)
def maintenance_calendar(request):
    """
    Planning en deux onglets :
    - « Par technicien » (par défaut) : le calendrier d'un technicien (?technician=, le premier par défaut) ;
    - « Tous les techniciens » (?vue=tous) : une ligne par technicien sur la semaine, pour voir la charge
      de chacun et qui est libre (interventions et travaux de chantier).
    """
    technicians = Technician.objects.select_related('user').order_by('user__first_name', 'user__last_name', 'user__username')
    view_mode = 'tous' if request.GET.get('vue') == 'tous' else 'technicien'
    context = {
        'page_title': "Calendrier des Interventions",
        'technicians': technicians,
        'view_mode': view_mode,
    }
    if view_mode == 'tous':
        ids = ','.join(str(t.pk) for t in technicians)
        context['resources'] = [{'id': t.pk, 'title': str(t)} for t in technicians]
        context['events_url'] = f"{reverse('api_events')}?technicians={ids}" if ids else None
    else:
        technician_id = request.GET.get('technician') or ''
        selected_technician = (technicians.filter(pk=technician_id).first() if technician_id.isdigit() else None) or technicians.first()
        context['selected_technician'] = selected_technician
        context['events_url'] = f"{reverse('api_events')}?technician={selected_technician.pk}" if selected_technician else None
    return render(request, 'maintenance/calendar.html', context)

from django.http import JsonResponse

@require_permission(perms.BUILDING_VIEW)
def api_get_buildings(request):
    """Lieux d'un client au format JSON (formulaire de ticket)."""
    client_id = request.GET.get('client_id')
    from inventory.models import Building

    # ?id=<pk> : résumé d'un lieu pour la fiche affichée dans le formulaire d'intervention.
    building_id = request.GET.get('id')
    if building_id:
        building = Building.objects.select_related('client').filter(pk=building_id).first() if building_id.isdigit() else None
        if building is None:
            return JsonResponse({}, status=404)
        return JsonResponse({
            'address': building.address,
            'access_notes': building.access_notes,
            'contact': building.client.contact_name,
            'phone': building.client.phone,
            'navigation_url': building.navigation_url,
            'url': reverse('building_detail', args=[building.pk]),
        })

    # Lieux actifs seulement : un lieu archivé ne reçoit plus d'intervention.
    buildings = Building.objects.filter(client_id=client_id, is_active=True).values('id', 'name')
    return JsonResponse(list(buildings), safe=False)

@require_permission(perms.EQUIPMENT_VIEW)
def api_get_equipments(request):
    """Équipements d'un lieu au format JSON, avec recherche par nom ou numéro de série."""
    building_id = request.GET.get('building_id')
    search = request.GET.get('search')
    from inventory.models import Equipment

    equipments = Equipment.objects.select_related('equipment_type', 'building').all()

    # ?id=<pk> : résumé d'un équipement pour la fiche affichée dans le formulaire d'intervention.
    equipment_id = request.GET.get('id')
    if equipment_id:
        equipment = equipments.filter(pk=equipment_id).first() if equipment_id.isdigit() else None
        if equipment is None:
            return JsonResponse({}, status=404)
        # Dernière intervention clôturée sur l'appareil, avant maintenant : récurrence, ce qui s'est passé.
        # Donnée d'une intervention : seulement pour qui a le droit de les voir.
        last = None if not has_permissions(request.user, (perms.TICKET_VIEW,)) else (MaintenanceTicket.objects
                .filter(equipment=equipment, status='done', effective_end__lte=timezone.now())
                .order_by('-effective_end').first())
        last_ticket = None
        if last:
            last_ticket = {
                'label': f"#{last.pk} · {timezone.localtime(last.effective_end):%d/%m/%Y} · {last.get_type_display()}",
                'url': reverse('ticket_detail', args=[last.pk]),
            }
        return JsonResponse({
            'last_ticket': last_ticket,
            'name': equipment.name,
            'type': equipment.equipment_type.name,
            'serial_number': equipment.serial_number,
            'building': equipment.building.name,
            'installed_at': equipment.installed_at.strftime('%d/%m/%Y'),
            'url': reverse('equipment_detail', args=[equipment.pk]),
        })

    # Appareils actifs seulement : un appareil archivé ne reçoit plus d'intervention.
    equipments = equipments.filter(is_active=True)
    if building_id:
        equipments = equipments.filter(building_id=building_id)
    if search:
        equipments = equipments.filter(serial_number__icontains=search) | equipments.filter(name__icontains=search)

    # Tri croissant par type d'équipement puis par nom, pour un regroupement par type côté client.
    equipments = equipments.order_by('equipment_type__name', 'name')
    if search:
        equipments = equipments[:20]

    if search:
        data = [{
            'id': e.id,
            'text': f"{e.name} ({e.serial_number}) - {e.building.name}",
            'type': e.equipment_type.name,
        } for e in equipments]
    else:
        data = [{
            'id': e.id,
            'text': f"{e.name} ({e.serial_number})",
            'type': e.equipment_type.name,
        } for e in equipments]
    return JsonResponse(data, safe=False)

def _parse_calendar_bound(value):
    """Borne envoyée par FullCalendar (date ou date-heure ISO 8601), rendue « aware », ou None."""
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed is None:
        day = parse_date(value)
        if day is None:
            return None
        parsed = datetime.datetime.combine(day, datetime.time.min)
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed

def _resource_events(request, technician_ids, range_start, range_end):
    """
    Événements de plusieurs techniciens pour la vue « ressources » (une ligne par technicien) :
    la copie de chaque ticket dans le calendrier de chacun, aux heures de cette copie,
    avec `resourceId` = numéro du technicien. `busy` : l'intervention occupe encore le créneau
    (en attente, planifiée, en cours) ; une intervention terminée ou annulée reste affichée sans bloquer.
    """
    ids = [int(pk) for pk in technician_ids.split(',') if pk.strip().isdigit()][:100]
    exclude_id = request.GET.get('exclude')
    events = []
    for technician in Technician.objects.filter(pk__in=ids).select_related('user'):
        copies = assigned_ticket_ids(get_technician_calendar(technician))
        if range_start and range_end:
            copies = copies.filter(event__start__lt=range_end, event__end__gt=range_start)
        if exclude_id and exclude_id.isdigit():
            copies = copies.exclude(object_id=int(exclude_id))
        bounds = {row['object_id']: (row['event__start'], row['event__end'])
                  for row in copies.values('object_id', 'event__start', 'event__end')}
        tickets = MaintenanceTicket.objects.filter(pk__in=bounds).select_related(
            'equipment', 'building', 'building__client')
        for ticket in tickets:
            start, end = bounds[ticket.pk]
            events.append({
                'id': f"{ticket.id}-{technician.pk}",
                'title': f"#{ticket.id} {ticket.building.client.name} · {ticket.subject}",
                'start': start.isoformat(),
                'end': end.isoformat(),
                'url': reverse('ticket_detail', args=[ticket.pk]),
                'extendedProps': {
                    'resourceId': technician.pk,
                    'ticketId': ticket.id,
                    'status': ticket.get_status_display(),
                    'busy': ticket.status in ('pending', 'planned', 'in_progress'),
                },
                'classNames': ['smo-tile', f'smo-type-{ticket.type}', f'smo-status-{ticket.status}'],
            })
    return events


@require_permission(perms.TICKET_VIEW)
def api_events(request):
    """
    Retourne les tickets au format JSON pour FullCalendar.
    - Vue globale : tous les tickets, à leur créneau prévu.
    - ?technician=<pk> : les tickets copiés dans le calendrier de ce technicien, aux heures de
      ces copies (le réel dès qu'il existe).
    ?start= / ?end= (envoyés par FullCalendar) : uniquement la période affichée.
    ?exclude=<pk> : sans ce ticket (le ticket en cours de dispatching).
    Planning d'un ou de plusieurs techniciens (?technician=, ?technicians=) : droit de voir les techniciens.
    """
    if ((request.GET.get('technicians') is not None or request.GET.get('technician'))
            and not has_permissions(request.user, (perms.TECHNICIAN_VIEW,))):
        raise PermissionDenied
    range_start = _parse_calendar_bound(request.GET.get('start'))
    range_end = _parse_calendar_bound(request.GET.get('end'))
    in_range = range_start and range_end

    technician_ids = request.GET.get('technicians')
    if technician_ids is not None:
        return JsonResponse(_resource_events(request, technician_ids, range_start, range_end), safe=False)

    technician_id = request.GET.get('technician')
    if technician_id:
        if not technician_id.isdigit():
            return JsonResponse([], safe=False)
        calendar = get_technician_calendar(get_object_or_404(Technician, pk=technician_id))
        ticket_ids = assigned_ticket_ids(calendar)
        if in_range:
            ticket_ids = ticket_ids.filter(event__start__lt=range_end, event__end__gt=range_start)
        tickets = MaintenanceTicket.objects.filter(pk__in=ticket_ids)
        # Heures de la copie dans le calendrier du technicien : pour une équipe, ses heures à lui.
        copy_bounds = {
            row['object_id']: (row['event__start'], row['event__end'])
            for row in ticket_ids.values('object_id', 'event__start', 'event__end')
        }
        bounds = lambda ticket: copy_bounds.get(ticket.pk) or ticket_event_bounds(ticket)
    else:
        tickets = MaintenanceTicket.objects.all()
        if in_range:
            tickets = tickets.filter(planned_start__lt=range_end, planned_end__gt=range_start)
        bounds = lambda ticket: (ticket.planned_start, ticket.planned_end)
    exclude_id = request.GET.get('exclude')
    if exclude_id and exclude_id.isdigit():
        tickets = tickets.exclude(pk=exclude_id)
    tickets = tickets.select_related('equipment', 'technician', 'building', 'building__client')

    events = []
    for ticket in tickets:
        display_start, display_end = bounds(ticket)

        # Tuile : société cliente d'abord (« chez IKEA »), puis l'appareil. Le statut est
        # donné par la lampe en haut à droite de la tuile, plus dans le texte.
        events.append({
            'id': ticket.id,
            'title': f"{ticket.building.client.name} · {ticket.subject}",
            'start': display_start.isoformat(),
            'end': display_end.isoformat(),
            'extendedProps': {
                'technician': ", ".join(str(t) for t in ticket.assigned_technicians()) or str(None),
                'client': ticket.building.client.name,
                'building': ticket.building.name,
                'status': ticket.get_status_display(),
            },
            # Tuile : bandeau de la couleur du type, fond selon le statut (styles dans _planning_assets.html).
            'classNames': ['smo-tile', f'smo-type-{ticket.type}', f'smo-status-{ticket.status}'],
        })
    
    return JsonResponse(events, safe=False)
