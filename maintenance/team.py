"""
Fichier : team.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Interventions d'équipe. Chaque technicien a sa session : il démarre, fait des pauses,
              reprend et arrête de son côté. L'intervention passe « En cours » au premier démarrage
              et se clôture quand plus personne n'est au travail ni en pause. Une heure saisie après
              coup (oubli) est enregistrée comme « déclarée », jamais en silence.
"""

import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import MaintenanceTicket, TeamMember, TicketComment, WorkPeriod, sync_technician_copies
from plugins_system.hooks import ticket_action_blockers

# Session d'un technicien dans une intervention d'équipe.
NOT_STARTED = 'not_started'
WORKING = 'working'
PAUSED = 'paused'
FINISHED = 'finished'

# Une heure déclarée ne peut pas être dans le futur (marge d'horloge) ni trop ancienne.
DECLARED_FUTURE_MARGIN = datetime.timedelta(minutes=5)
DECLARED_MAX_AGE = datetime.timedelta(days=7)
# En dessous de cet écart avec l'heure de la saisie, l'heure n'est pas marquée « déclarée ».
DECLARED_TOLERANCE = datetime.timedelta(minutes=2)


class TeamError(Exception):
    """Action refusée sur une session d'équipe ; le message est destiné à l'utilisateur."""


def assigned_to(technician):
    """Filtre des interventions d'un technicien : la sienne en individuel, ou celles où il est dans l'équipe."""
    if technician is None:
        # Sans technicien, aucun ticket (et surtout pas ceux « sans technicien »).
        return Q(pk__in=[])
    return Q(technician=technician) | Q(pk__in=TeamMember.objects.filter(technician=technician).values('ticket_id'))


def member_state(member):
    """État de la session : pas démarrée, au travail, en pause ou arrêtée."""
    periods = list(member.periods.all())
    if not periods:
        return NOT_STARTED
    if any(period.ended_at is None for period in periods):
        return WORKING
    return FINISHED if member.finished_at else PAUSED


def open_period(member):
    """Période de travail en cours du membre, ou None."""
    return member.periods.filter(ended_at__isnull=True).first()


def member_minutes(member):
    """Temps de travail du membre en minutes (périodes terminées ; la période en cours compte jusqu'à maintenant)."""
    now = timezone.now()
    return sum(((period.ended_at or now) - period.started_at).total_seconds() for period in member.periods.all()) / 60


def present_members(ticket):
    """Membres encore au travail ou en pause : tant qu'il y en a, l'intervention ne se clôture pas."""
    return [member for member in ticket.members.select_related('technician__user') if member_state(member) in (WORKING, PAUSED)]


def get_member(ticket, technician):
    """Session du technicien dans l'intervention d'équipe, ou None s'il n'en fait pas partie."""
    if not ticket.is_team or technician is None:
        return None
    return ticket.members.filter(technician=technician).first()


def resolve_time(declared, now=None, not_before=None):
    """
    Heure de l'action et indicateur « déclarée ». Sans heure saisie : maintenant. Une heure saisie
    doit être passée (5 min de marge), de moins de 7 jours, et après `not_before`.
    """
    now = now or timezone.now()
    if declared is None:
        return now, False
    if timezone.is_naive(declared):
        declared = timezone.make_aware(declared)
    if declared > now + DECLARED_FUTURE_MARGIN:
        raise TeamError(_("L'heure indiquée est dans le futur."))
    if declared < now - DECLARED_MAX_AGE:
        raise TeamError(_("L'heure indiquée date de plus de 7 jours."))
    if not_before and declared <= not_before:
        raise TeamError(_("L'heure indiquée doit être après %(time)s.") % {
            'time': f"{timezone.localtime(not_before):%d/%m %H:%M}"})
    return min(declared, now), abs(now - declared) > DECLARED_TOLERANCE


def set_team(ticket, technicians):
    """
    Fixe l'équipe d'une intervention pas encore démarrée : ajoute les nouveaux techniciens, retire
    ceux qui n'y sont plus (et leur copie de calendrier), puis recalcule le statut.
    """
    wanted = {technician.pk: technician for technician in technicians}
    with transaction.atomic():
        ticket.members.exclude(technician_id__in=wanted).delete()
        current = set(ticket.members.values_list('technician_id', flat=True))
        for pk, technician in wanted.items():
            if pk not in current:
                TeamMember.objects.create(ticket=ticket, technician=technician)
        # Le statut « Planifié » / « En attente » dépend de l'équipe ; le save resynchronise les calendriers.
        ticket.save()


def _other_open_period(technician, ticket):
    """Période en cours du technicien dans une autre intervention d'équipe, ou None."""
    return WorkPeriod.objects.filter(
        member__technician=technician, ended_at__isnull=True,
    ).exclude(member__ticket=ticket).select_related('member__ticket').first()


def start_work(ticket, technician, declared=None, latitude=None, longitude=None, now=None):
    """
    Démarre (ou reprend après une pause ou un arrêt) la session du technicien. Le premier
    démarrage fait passer l'intervention « En cours ». Une seule période ouverte à la fois par
    technicien, toutes interventions confondues.
    """
    with transaction.atomic():
        ticket = MaintenanceTicket.objects.select_for_update().get(pk=ticket.pk)
        member = get_member(ticket, technician)
        if member is None:
            raise TeamError(_("Vous ne faites pas partie de l'équipe de cette intervention."))
        if ticket.status not in ('planned', 'in_progress'):
            raise TeamError(_("Cette intervention ne peut pas être démarrée."))
        blockers = ticket_action_blockers(ticket, 'start', technician.user)
        if blockers:
            raise TeamError(" ".join(blockers))
        state = member_state(member)
        if state == WORKING:
            raise TeamError(_("Votre session est déjà démarrée."))
        other = _other_open_period(technician, ticket)
        if other:
            raise TeamError(_("Votre session de l'intervention #%(id)s est encore en cours : mettez-la en pause ou arrêtez-la d'abord.") % {
                'id': other.member.ticket_id})
        last = member.periods.order_by('-started_at').first()
        at, is_declared = resolve_time(declared, now, not_before=last.ended_at if last else None)

        WorkPeriod.objects.create(
            member=member, started_at=at, start_declared=is_declared,
            start_latitude=latitude, start_longitude=longitude,
        )
        if member.finished_at:
            member.finished_at = None
            member.save(update_fields=['finished_at'])

        if ticket.status == 'planned':
            ticket.status = 'in_progress'
            ticket.effective_start = at
            ticket.start_latitude, ticket.start_longitude = latitude, longitude
            ticket.save()
        else:
            if ticket.effective_start is None or at < ticket.effective_start:
                ticket.effective_start = at
                ticket.save(update_fields=['effective_start', 'updated_at'])
            sync_technician_copies(ticket)
    return member


def _close_period(member, declared, now, user):
    """Termine la période en cours du membre (s'il en a une) à l'heure donnée ou maintenant."""
    period = open_period(member)
    if period is None:
        return None
    at, is_declared = resolve_time(declared, now, not_before=period.started_at)
    period.ended_at = at
    period.end_declared = is_declared
    period.ended_recorded_at = now or timezone.now()
    period.ended_by = user
    period.save()
    return at


def pause_work(ticket, technician, declared=None, user=None, now=None):
    """Met la session du technicien en pause : il reste présent, l'intervention ne se clôture pas."""
    with transaction.atomic():
        ticket = MaintenanceTicket.objects.select_for_update().get(pk=ticket.pk)
        member = get_member(ticket, technician)
        if member is None or member_state(member) != WORKING:
            raise TeamError(_("Votre session n'est pas en cours."))
        _close_period(member, declared, now, user)
        sync_technician_copies(ticket)
    return member


def finish_work(ticket, technician, declared=None, comment='', user=None, now=None):
    """
    Arrête la session du technicien (au travail ou en pause), avec son commentaire. L'intervention
    reste en cours tant que d'autres sont présents. Retourne True si plus personne n'est présent :
    l'intervention attend alors sa clôture (close_team_ticket).
    """
    with transaction.atomic():
        ticket = MaintenanceTicket.objects.select_for_update().get(pk=ticket.pk)
        member = get_member(ticket, technician)
        if member is None or member_state(member) not in (WORKING, PAUSED):
            raise TeamError(_("Votre session n'est pas en cours."))
        ended = _close_period(member, declared, now, user)
        member.finished_at = ended or member.periods.order_by('-ended_at').first().ended_at
        member.save(update_fields=['finished_at'])
        comment = (comment or '').strip()
        if comment:
            TicketComment.objects.create(ticket=ticket, author=user or technician.user, text=comment)
        sync_technician_copies(ticket)
        return not present_members(ticket)


def close_team_ticket(ticket, final_status, report, user=None, now=None):
    """
    Clôture une intervention d'équipe quand plus personne n'est présent : Terminé, ou À replanifier
    (ticket de suite, comme une intervention individuelle). La fin réelle est le dernier arrêt.
    """
    from .services import reschedule_ticket

    if final_status not in ('done', 'to_reschedule'):
        raise TeamError(_("Résultat de clôture inconnu."))
    report = (report or '').strip()
    if not report:
        raise TeamError(_("Le rapport d'intervention est obligatoire pour clôturer."))
    with transaction.atomic():
        ticket = MaintenanceTicket.objects.select_for_update().get(pk=ticket.pk)
        if not ticket.is_team or ticket.status != 'in_progress':
            raise TeamError(_("Cette intervention n'est pas en cours."))
        present = present_members(ticket)
        if present:
            raise TeamError(_("Clôture impossible : %(names)s n'a pas encore arrêté sa session.") % {
                'names': ", ".join(str(member.technician) for member in present)})
        blockers = ticket_action_blockers(ticket, 'close', user, final_status=final_status)
        if blockers:
            raise TeamError(" ".join(blockers))
        ends = WorkPeriod.objects.filter(member__ticket=ticket).exclude(ended_at=None).order_by('-ended_at')
        ended_at = ends.first().ended_at if ends.exists() else (now or timezone.now())
        if final_status == 'to_reschedule':
            return reschedule_ticket(ticket, report, ended_at=ended_at)
        ticket.intervention_report = report
        ticket.status = 'done'
        ticket.effective_end = ended_at
        ticket.save()
    return None


def declare_end(ticket, technician, declared, user, now=None):
    """
    Le gestionnaire déclare l'heure de départ d'un technicien qui a oublié d'arrêter sa session.
    L'heure est enregistrée comme déclarée, avec son auteur.
    """
    if declared is None:
        raise TeamError(_("Indiquez l'heure de départ."))
    with transaction.atomic():
        ticket = MaintenanceTicket.objects.select_for_update().get(pk=ticket.pk)
        member = get_member(ticket, technician)
        if member is None or member_state(member) not in (WORKING, PAUSED):
            raise TeamError(_("Ce technicien n'a pas de session en cours."))
        at, _declared = resolve_time(declared, now)
        period = open_period(member)
        if period is not None:
            if at <= period.started_at:
                raise TeamError(_("L'heure indiquée doit être après %(time)s.") % {
                    'time': f"{timezone.localtime(period.started_at):%d/%m %H:%M}"})
            period.ended_at = at
            period.end_declared = True
            period.ended_recorded_at = now or timezone.now()
            period.ended_by = user
            period.save()
        member.finished_at = at if period is not None else member.periods.order_by('-ended_at').first().ended_at
        member.save(update_fields=['finished_at'])
        sync_technician_copies(ticket)
