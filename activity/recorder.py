"""
Fichier : recorder.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Écriture du journal pour ce que django-auditlog ne voit pas : connexions, droits, modifications en masse.
"""

import copy
from itertools import groupby

from auditlog.context import auditlog_disabled
from auditlog.diff import model_instance_diff
from auditlog.registry import auditlog
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from accounts.security import get_client_ip
from activity.models import ActivityEntry

UPDATE = ActivityEntry.Action.UPDATE


def _about(instance, **values):
    return ActivityEntry(content_type=ContentType.objects.get_for_model(instance), object_pk=str(instance.pk),
                         object_id=instance.pk if isinstance(instance.pk, int) else None, action=UPDATE, **values)


def record_user_event(event, user, request=None, actor=None):
    """Connexion, déconnexion ou changement de mot de passe de `user` ; l'adresse IP n'est gardée que pour l'accès."""
    _about(user, event=event, object_repr=user.get_username(), actor=actor,
           remote_addr=(get_client_ip(request) or None) if request is not None else None).save()


def record_login_failure(username, request=None):
    """Échec de connexion : aucun auteur (personne n'est identifié), seulement le nom saisi."""
    ActivityEntry.objects.create(
        content_type=ContentType.objects.get_for_model(get_user_model()), object_pk='', action=UPDATE,
        event=ActivityEntry.LOGIN_FAILED, object_repr=str(username or '')[:150],
        remote_addr=(get_client_ip(request) or None) if request is not None else None)


def record_rights(rows):
    """
    Changements de droits déjà mis en forme par accounts.audit : une ligne par compte ou rôle et par sens, avec la
    liste des droits. Les statuts (actif, équipe, superutilisateur) sont des champs du compte, suivis comme tels.
    """
    from accounts.models import PermissionChange

    def key(row):
        target = row.get('user') or row['group']
        return row['kind'], row['action'], target._meta.label, target.pk
    rows = [row for row in rows if row['kind'] != PermissionChange.USER_FLAG]
    for (kind, action, _label, _pk), found in groupby(sorted(rows, key=key), key=key):
        found = list(found)
        event = ActivityEntry.RIGHTS_ADDED if action == PermissionChange.ADDED else ActivityEntry.RIGHTS_REMOVED
        _about(found[0].get('user') or found[0]['group'], event=event, object_repr=found[0]['target_label'],
               additional_data={'kind': kind, 'values': sorted(row['value'] for row in found)}).save()


@transaction.atomic
def tracked_update(queryset, **values):
    """
    `queryset.update(**values)` avec une ligne de journal par élément réellement modifié : update() n'envoie aucun
    signal, le journal ne le verrait pas. Renvoie le nombre de lignes mises à jour.
    """
    if not auditlog.contains(queryset.model) or auditlog_disabled.get():
        return queryset.update(**values)
    entries = []
    for old in queryset:
        new = copy.copy(old)
        for name, value in values.items():
            setattr(new, name, value)
        changes = model_instance_diff(old, new, fields_to_check=list(values))
        if changes:
            entry = _about(old, object_repr=str(old), changes=changes)
            entry.complete()
            entries.append(entry)
    count = queryset.update(**values)
    ActivityEntry.objects.bulk_create(entries)
    return count
