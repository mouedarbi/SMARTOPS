"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : technician
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Vues de l'application web mobile des techniciens : connexion, tableau de bord,
              démarrage et clôture des interventions, photos, historique et profil.
"""

from plugins_system.hooks import ticket_action_blockers
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.conf import settings
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from maintenance.models import MaintenanceTicket, InterventionPhoto
from maintenance.forms import InterventionPhotoForm
from maintenance.services import (
    equipment_characteristics, equipment_history, related_ticket_ids, reschedule_ticket, technician_tickets,
    with_display_start,
)
from maintenance.team import (
    FINISHED, NOT_STARTED, PAUSED, WORKING, TeamError, assigned_to, close_team_ticket, finish_work, get_member,
    member_minutes, member_state, pause_work, present_members, start_work,
)
from maintenance.templatetags.ticket_links import referenced_ticket_ids

def is_technician(user):
    """Vrai si l'utilisateur connecté est technicien."""
    return user.is_authenticated and user.role == 'technician'

def technician_root(request):
    """
    Point d'entrée /technician/ : redirige vers le dashboard si connecté en technicien,
    ou vers la page de login technicien sinon.
    """
    if request.user.is_authenticated and getattr(request.user, 'role', None) == 'technician':
        return redirect('technician_dashboard')
    return redirect('technician_login')

def technician_login(request):
    """
    Vue de connexion dédiée aux techniciens.
    """
    if request.user.is_authenticated:
        if request.user.is_technician:
            return redirect('technician_dashboard')
        return redirect('dashboard') 

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        
        if user is not None:
            if user.role == 'technician':
                login(request, user)
                next_url = request.GET.get('next') or request.POST.get('next')
                if next_url and next_url.startswith('/technician/'):
                    return redirect(next_url)
                return redirect('technician_dashboard')
            else:
                messages.error(request, _("Accès réservé au personnel technique."))
        else:
            messages.error(request, _("Identifiants incorrects."))
    
    return render(request, 'technician/login.html', {
        'page_title': _('Connexion Technicien')
    })

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
def technician_dashboard(request):
    """
    Dashboard principal du technicien (Liste des interventions).
    """
    now = timezone.now()
    # Bornes du jour dans le fuseau local (TIME_ZONE), pas en UTC
    today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)
    week_end = today_start + timedelta(days=7)

    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('login')

    # Interventions du calendrier du technicien, datées par leur début effectif si démarrées, sinon prévu
    tickets = with_display_start(technician_tickets(tech_profile))

    tickets_today = tickets.filter(
        display_start__gte=today_start,
        display_start__lt=today_end
    ).order_by('display_start')

    tickets_week = tickets.filter(
        display_start__gte=today_start,
        display_start__lt=week_end
    ).order_by('display_start')

    # Interventions des jours précédents qui n'ont pas été clôturées
    tickets_overdue = tickets.filter(
        planned_start__lt=today_start,
        status__in=['pending', 'planned', 'in_progress'],
    ).order_by('planned_start')

    context = {
        'page_title': _('Mon Planning'),
        'tickets_today': tickets_today,
        'tickets_week': tickets_week,
        'tickets_overdue': tickets_overdue,
        'now': now,
    }
    return render(request, 'technician/dashboard.html', context)

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
def technician_history(request):
    """
    Historique des interventions du technicien (terminées, à replanifier ou annulées).
    """
    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('technician_dashboard')

    tickets = (
        with_display_start(MaintenanceTicket.objects)
        .filter(assigned_to(tech_profile), status__in=['done', 'to_reschedule', 'canceled'])
        .select_related('equipment', 'building')
        .order_by('-display_start', '-id')
    )
    page = Paginator(tickets, 20).get_page(request.GET.get('page'))

    return render(request, 'technician/history.html', {
        'page_title': _('Historique'),
        'page': page,
        'now': timezone.now(),
    })

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
def technician_profile(request):
    """
    Profil du technicien : identité, spécialités et récapitulatif de son activité.
    """
    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('technician_dashboard')

    # Langue de l'interface choisie par le technicien (prise en compte dès la page suivante).
    if request.method == 'POST' and request.POST.get('language') in dict(settings.LANGUAGES):
        request.user.language = request.POST['language']
        request.user.save(update_fields=['language'])
        return redirect('technician_profile')

    stats = MaintenanceTicket.objects.filter(assigned_to(tech_profile)).aggregate(
        done=Count('id', filter=Q(status='done')),
        in_progress=Count('id', filter=Q(status='in_progress')),
        upcoming=Count('id', filter=Q(status__in=['pending', 'planned'])),
    )

    return render(request, 'technician/profile.html', {
        'page_title': _('Mon profil'),
        'tech_profile': tech_profile,
        'stats': stats,
        'languages': settings.LANGUAGES,
        'now': timezone.now(),
    })

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
def technician_ticket_detail(request, pk):
    """
    Vue détaillée d'une intervention pour le technicien. Il peut aussi consulter, en lecture
    seule, les tickets liés aux siens (intervention d'origine ou ticket de suite), même
    assignés à un collègue.
    """
    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('technician_dashboard')

    ticket = get_object_or_404(
        MaintenanceTicket.objects.select_related('equipment__equipment_type', 'building__client'), pk=pk,
    )
    member = get_member(ticket, tech_profile)
    is_own = ticket.technician_id == tech_profile.pk or member is not None
    related_ids = related_ticket_ids(tech_profile)
    if not is_own and ticket.pk not in related_ids:
        raise Http404

    if request.method == 'POST' and not is_own:
        raise Http404
    if request.method == 'POST':
        action = request.POST.get('action')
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
                messages.success(request, _("Photo ajoutée."))
            else:
                messages.error(request, _("Le fichier envoyé n'est pas une image valide."))
        elif action == 'delete_photo':
            photo = ticket.photos.filter(pk=request.POST.get('photo_id'), uploaded_by=request.user).first()
            if photo:
                photo.delete()
                messages.success(request, _("Photo supprimée."))
        return redirect('technician_ticket_detail', pk=ticket.id)

    # Caractéristiques de l'appareil ; une date (AAAA-MM-JJ) devient une date pour l'affichage d/m/Y.
    characteristics = equipment_characteristics(ticket.equipment) if ticket.equipment_id else []
    for row in characteristics:
        if row['type'] == 'date' and isinstance(row['value'], str):
            row['value'] = parse_date(row['value']) or row['value']

    context = {
        'page_title': _("Intervention #%(id)s") % {'id': ticket.id},
        'ticket': ticket,
        'characteristics': characteristics,
        'history': equipment_history(ticket),
        'now': timezone.now(),
        'photos': ticket.photos.all(),
        'is_own': is_own,
        **_team_context(ticket, member),
        # Liens vers les tickets cités dans la description, limités à ceux qu'il peut ouvrir
        'linkable_ids': set(MaintenanceTicket.objects.filter(
            assigned_to(tech_profile) | Q(pk__in=related_ids),
            pk__in=referenced_ticket_ids(ticket.description),
        ).values_list('pk', flat=True)),
    }
    return render(request, 'technician/ticket_detail.html', context)

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
@require_POST
def start_intervention(request, pk):
    """
    Démarre l'intervention : Change le statut, enregistre l'heure de début
    et, si le navigateur l'a fournie, la position GPS de départ.
    """
    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('technician_dashboard')

    ticket = get_object_or_404(MaintenanceTicket.objects.filter(assigned_to(tech_profile)), pk=pk)

    if ticket.is_team:
        try:
            start_work(
                ticket, tech_profile, declared=_declared_time(request),
                latitude=_coordinate(request.POST.get('latitude')), longitude=_coordinate(request.POST.get('longitude')),
            )
        except TeamError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, _("Session démarrée. Bon travail !"))
        return redirect('technician_ticket_detail', pk=pk)

    if ticket.status in ['pending', 'planned']:
        blockers = ticket_action_blockers(ticket, 'start', request.user)
        if blockers:
            for message in blockers:
                messages.error(request, message)
            return redirect('technician_ticket_detail', pk=pk)
        ticket.status = 'in_progress'
        ticket.effective_start = timezone.now()

        latitude = request.POST.get('latitude')
        longitude = request.POST.get('longitude')
        if latitude and longitude:
            try:
                ticket.start_latitude = Decimal(latitude)
                ticket.start_longitude = Decimal(longitude)
            except InvalidOperation:
                pass

        ticket.save()
        messages.success(request, _("Intervention démarrée. Bon travail !"))
    else:
        messages.warning(request, _("Cette intervention ne peut pas être démarrée."))

    return redirect('technician_ticket_detail', pk=pk)

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
def stop_intervention(request, pk):
    """
    Clôture de l'intervention (Phase 5) : saisie du rapport terrain,
    choix du statut final (terminé / à replanifier) puis horodatage de fin.

    GET  : affiche le formulaire de rapport.
    POST : enregistre le rapport et clôture l'intervention.
    """
    try:
        tech_profile = request.user.technician_profile
    except Exception:
        messages.error(request, _("Profil technicien introuvable."))
        return redirect('technician_dashboard')

    ticket = get_object_or_404(MaintenanceTicket.objects.filter(assigned_to(tech_profile)), pk=pk)

    if ticket.status != 'in_progress':
        messages.warning(request, _("Cette intervention n'est pas en cours."))
        return redirect('technician_ticket_detail', pk=pk)
    if ticket.is_team:
        return _team_stop(request, ticket, tech_profile)

    if request.method == 'POST':
        report = (request.POST.get('intervention_report') or '').strip()
        final_status = request.POST.get('final_status', 'done')
        if final_status not in ('done', 'to_reschedule'):
            final_status = 'done'

        blockers = ticket_action_blockers(ticket, 'close', request.user, final_status=final_status)
        if not report or blockers:
            for message in blockers or [_("Le rapport d'intervention est obligatoire pour clôturer.")]:
                messages.error(request, message)
            return render(request, 'technician/intervention_report.html', {
                'page_title': _("Rapport #%(id)s") % {'id': ticket.id},
                'ticket': ticket,
                'now': timezone.now(),
                'report_value': report,
                'final_status': final_status,
            })

        if final_status == 'to_reschedule':
            follow_up = reschedule_ticket(ticket, report)
            messages.success(
                request,
                _("Rapport enregistré. Intervention clôturée, ticket de suite #%(id)s transmis au dispatching.") % {'id': follow_up.id},
            )
        else:
            ticket.intervention_report = report
            ticket.status = final_status
            ticket.effective_end = timezone.now()
            ticket.save()
            messages.success(request, _("Intervention clôturée. Merci et bon travail !"))
        return redirect('technician_ticket_detail', pk=pk)

    return render(request, 'technician/intervention_report.html', {
        'page_title': _("Rapport #%(id)s") % {'id': ticket.id},
        'ticket': ticket,
        'now': timezone.now(),
        'report_value': ticket.intervention_report,
        'final_status': 'done',
    })

@login_required(login_url='technician_login')
@user_passes_test(is_technician, login_url='technician_login')
@require_POST
def pause_intervention(request, pk):
    """Intervention d'équipe : met la session du technicien en pause (il reste présent)."""
    tech_profile = getattr(request.user, 'technician_profile', None)
    if tech_profile is None:
        raise Http404
    ticket = get_object_or_404(MaintenanceTicket.objects.filter(assigned_to(tech_profile)), pk=pk)
    try:
        pause_work(ticket, tech_profile, declared=_declared_time(request), user=request.user)
    except TeamError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Session en pause."))
    return redirect('technician_ticket_detail', pk=pk)


def _team_stop(request, ticket, tech_profile):
    """
    Intervention d'équipe. Session en cours ou en pause : arrêt avec commentaire (et heure de départ
    si oubli) ; si plus personne n'est présent ensuite, ce technicien clôture l'intervention dans le
    même formulaire. Session déjà arrêtée et plus personne présent : clôture seule.
    """
    member = get_member(ticket, tech_profile)
    state = member_state(member)
    present = present_members(ticket)
    stopping = state in (WORKING, PAUSED)
    # Il clôture s'il est le dernier présent, ou si tout le monde est déjà parti.
    closing = (stopping and [m.pk for m in present] == [member.pk]) or not present
    if not stopping and not closing:
        messages.warning(request, _("Votre session n'est pas en cours."))
        return redirect('technician_ticket_detail', pk=ticket.pk)

    values = {
        'comment': (request.POST.get('comment') or '').strip(),
        'report': (request.POST.get('intervention_report') or '').strip(),
        'final_status': request.POST.get('final_status') if request.POST.get('final_status') == 'to_reschedule' else 'done',
        'declared_at': request.POST.get('declared_at') or '',
    }
    if request.method == 'POST':
        try:
            if closing and not values['report']:
                raise TeamError(_("Le rapport d'intervention est obligatoire pour clôturer."))
            if closing:
                blockers = ticket_action_blockers(ticket, 'close', request.user, final_status=values['final_status'])
                if blockers:
                    raise TeamError(" ".join(blockers))
            nobody_left = True
            if stopping:
                nobody_left = finish_work(
                    ticket, tech_profile, declared=_declared_time(request), comment=values['comment'], user=request.user,
                )
            if closing and nobody_left:
                follow_up = close_team_ticket(ticket, values['final_status'], values['report'], user=request.user)
                if follow_up:
                    messages.success(request, _("Rapport enregistré. Intervention clôturée, ticket de suite #%(id)s transmis au dispatching.") % {'id': follow_up.id})
                else:
                    messages.success(request, _("Intervention clôturée. Merci et bon travail !"))
            else:
                messages.success(request, _("Session arrêtée. L'intervention reste en cours pour le reste de l'équipe."))
            return redirect('technician_ticket_detail', pk=ticket.pk)
        except TeamError as error:
            messages.error(request, str(error))

    return render(request, 'technician/team_stop.html', {
        'page_title': _("Rapport #%(id)s") % {'id': ticket.id},
        'ticket': ticket,
        'now': timezone.now(),
        'stopping': stopping,
        'closing': closing,
        'others_present': [m for m in present if m.pk != member.pk],
        **values,
    })


def _team_context(ticket, member):
    """Équipe affichée sur la fiche : état de chaque session, et celle du technicien connecté."""
    if not ticket.is_team:
        return {}
    members = list(ticket.members.select_related('technician__user').prefetch_related('periods'))
    for team_member in members:
        team_member.state = member_state(team_member)
        team_member.minutes = round(member_minutes(team_member))
    present = [m for m in members if m.state in (WORKING, PAUSED)]
    return {
        'team_members': members,
        'my_member': member,
        'my_state': member_state(member) if member else None,
        # Tout le monde est parti mais l'intervention n'est pas clôturée : un membre peut la clôturer.
        'team_needs_closing': ticket.status == 'in_progress' and not present,
        'state_labels': {NOT_STARTED: _("Pas démarré"), WORKING: _("Au travail"), PAUSED: _("En pause"), FINISHED: _("Arrêté")},
    }


def _declared_time(request):
    """Heure saisie par le technicien (oubli de démarrer ou d'arrêter), ou None."""
    value = request.POST.get('declared_at')
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed is None:
        raise TeamError(_("Heure indiquée invalide."))
    return parsed


def _coordinate(value):
    """Coordonnée GPS envoyée par le navigateur, ou None."""
    try:
        return Decimal(value) if value else None
    except InvalidOperation:
        return None


def technician_logout(request):
    """Déconnecte le technicien et revient à l'écran de connexion."""
    logout(request)
    return redirect('technician_login')
