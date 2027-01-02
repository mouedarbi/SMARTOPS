"""
Fichier : display.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Mise en forme des lignes du journal : action, élément, champs modifiés avec leurs libellés.
"""

import datetime

from django.contrib.auth.models import Permission
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.text import Truncator, capfirst
from django.utils.translation import gettext as _, gettext_lazy

from accounts.models import PermissionChange
from accounts.rights_display import module_label, permission_label
from activity.models import ActivityEntry
from activity.tracking import MASK

ACTION_LABELS = {
    ActivityEntry.Action.CREATE: gettext_lazy("Création"),
    ActivityEntry.Action.UPDATE: gettext_lazy("Modification"),
    ActivityEntry.Action.DELETE: gettext_lazy("Suppression"),
}
EMPTY = ('', 'None', '{}', '[]')
MAX_LENGTH = 200


def _value(field, value):
    """Valeur lisible : oui / non, libellé d'un choix, date à l'heure locale ; texte long coupé."""
    value = str(value)
    if value in EMPTY:
        return '—'
    if value == MASK:
        return MASK
    if isinstance(field, models.BooleanField):
        return _("oui") if value == 'True' else _("non")
    if isinstance(field, models.DateTimeField):
        moment = parse_datetime(value)
        if moment:
            moment = timezone.make_aware(moment, datetime.timezone.utc) if timezone.is_naive(moment) else moment
            return timezone.localtime(moment).strftime('%d/%m/%Y %H:%M')
    elif isinstance(field, models.DateField):
        day = parse_date(value)
        if day:
            return day.strftime('%d/%m/%Y')
    elif field is not None and field.choices:
        return str({str(key): label for key, label in field.flatchoices}.get(value, value))
    return Truncator(value).chars(MAX_LENGTH)


def _changes(entry, model):
    """[{'label', 'old', 'new'}] ; une création ne montre que les champs remplis, une suppression que l'ancien état."""
    rows = []
    for name, values in (entry.changes or {}).items():
        try:
            field = model._meta.get_field(name) if model else None
        except FieldDoesNotExist:
            field = None  # champ retiré depuis
        old, new = _value(field, values[0]), _value(field, values[1])
        if entry.action != ActivityEntry.Action.UPDATE and old == new == '—':
            continue
        rows.append({'label': capfirst(str(getattr(field, 'verbose_name', name))), 'old': old, 'new': new})
    return sorted(rows, key=lambda row: row['label'])


def _permission_labels(entries):
    """{« app.codename »: libellé} des permissions citées par ces lignes, en une requête."""
    codes = {value for entry in entries for value in (entry.additional_data or {}).get('values', ())
             if entry.additional_data.get('kind') in (PermissionChange.USER_PERMISSION, PermissionChange.GROUP_PERMISSION)}
    found = Permission.objects.select_related('content_type').filter(
        codename__in={code.partition('.')[2] for code in codes})
    labels = {f'{p.content_type.app_label}.{p.codename}': str(permission_label(p)) for p in found}
    return {code: labels.get(code, code) for code in codes}


def describe(entries):
    """Lignes prêtes à afficher, dans le même ordre."""
    entries = list(entries)
    permissions = _permission_labels(entries)
    kinds = dict(PermissionChange.KIND_CHOICES)
    rows = []
    for entry in entries:
        model = entry.content_type.model_class()
        data = entry.additional_data or {}
        rows.append({
            'entry': entry,
            'action': entry.get_event_display() if entry.event else ACTION_LABELS.get(entry.action, ''),
            'actor': entry.actor_label,
            # Module désinstallé : son modèle n'existe plus, la ligne reste lisible.
            'kind': capfirst(str(model._meta.verbose_name)) if model
                    else f'{module_label(entry.content_type.app_label)} / {entry.content_type.model}',
            'changes': _changes(entry, model),
            'rights_kind': kinds.get(data.get('kind'), ''),
            'rights': [permissions.get(value, value) for value in data.get('values', ())],
        })
    return rows
