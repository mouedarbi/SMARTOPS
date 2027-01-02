"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Écran du journal d'activité (Paramètres), en lecture seule.
"""

import datetime

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

from accounts import permissions as perms
from accounts.models import CustomUser
from accounts.permissions import require_permission
from activity.display import ACTION_LABELS, describe
from activity.models import ActivityEntry

PAGE_SIZE = 50
SYSTEM = 'system'

# Filtre par action : code dans l'adresse → lignes.
ACTION_FILTERS = {
    'create': (ACTION_LABELS[ActivityEntry.Action.CREATE], Q(event='', action=ActivityEntry.Action.CREATE)),
    'update': (ACTION_LABELS[ActivityEntry.Action.UPDATE], Q(event='', action=ActivityEntry.Action.UPDATE)),
    'delete': (ACTION_LABELS[ActivityEntry.Action.DELETE], Q(event='', action=ActivityEntry.Action.DELETE)),
    **{code: (label, Q(event=code)) for code, label in ActivityEntry.EVENT_CHOICES},
}


def _day(value):
    """Date saisie (AAAA-MM-JJ), ou None si elle est vide ou invalide."""
    try:
        return parse_date(value)
    except ValueError:
        return None


def _midnight(day):
    """Début du jour à l'heure locale (bornes calculées ici : pas de fuseaux horaires à installer dans MySQL)."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


@require_permission(perms.ACTIVITY_VIEW)
def activity_log(request):
    """Journal d'activité, du plus récent au plus ancien ; filtres par auteur, action, période et nom de l'élément."""
    filters = {name: request.GET.get(name, '').strip() for name in ('user', 'action', 'from', 'to', 'q')}
    entries = ActivityEntry.objects.select_related('content_type')
    if filters['user'] == SYSTEM:
        entries = entries.filter(actor__isnull=True)
    elif filters['user'].isdecimal():
        entries = entries.filter(actor_id=int(filters['user']))
    if filters['action'] in ACTION_FILTERS:
        entries = entries.filter(ACTION_FILTERS[filters['action']][1])
    start, end = _day(filters['from']), _day(filters['to'])
    if start:
        entries = entries.filter(timestamp__gte=_midnight(start))
    if end and end < datetime.date.max:
        entries = entries.filter(timestamp__lt=_midnight(end + datetime.timedelta(days=1)))
    if filters['q']:
        entries = entries.filter(object_repr__icontains=filters['q'])
    page = Paginator(entries, PAGE_SIZE).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    return render(request, 'activity/activity_log.html', {
        'page_obj': page,
        'rows': describe(page.object_list),
        'users': CustomUser.objects.order_by('username').only('pk', 'username'),
        'actions': [(code, label) for code, (label, _condition) in ACTION_FILTERS.items()],
        'user_filter': filters['user'],
        'action_filter': filters['action'],
        'from_filter': start.isoformat() if start else '',
        'to_filter': end.isoformat() if end else '',
        'q': filters['q'],
        'query': query.urlencode(),
        'page_title': _("Journal d'activité"),
    })
