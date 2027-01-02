"""
Fichier : services.py
Projet : SMARTOPS (Core Application)
Application : inventory
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Archivage des clients, lieux et appareils, partagé entre l'interface web et l'API.
              Les interventions servent de preuve (responsabilité de la société) : un élément qui a
              un historique est archivé, jamais supprimé.
"""

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _, ngettext

from activity.recorder import tracked_update
from maintenance.models import MaintenanceTicket
from plugins_system.hooks import deletion_blockers

from .models import Building, Client, Equipment

# Interventions qui attendent encore d'être faites : elles empêchent l'archivage.
OPEN_STATUSES = ('pending', 'planned', 'in_progress')


class ArchiveError(Exception):
    """Archivage ou réactivation refusé ; le message est destiné à l'utilisateur."""


def _equipments(obj):
    """Appareils concernés par l'archivage d'un client, d'un lieu ou d'un appareil."""
    if isinstance(obj, Client):
        return Equipment.objects.filter(building__client=obj)
    if isinstance(obj, Building):
        return Equipment.objects.filter(building=obj)
    return Equipment.objects.filter(pk=obj.pk)


def open_tickets(obj):
    """Interventions en attente, planifiées ou en cours sur le client, le lieu ou l'appareil."""
    if isinstance(obj, Client):
        tickets = MaintenanceTicket.objects.filter(building__client=obj)
    elif isinstance(obj, Building):
        tickets = MaintenanceTicket.objects.filter(building=obj)
    else:
        tickets = MaintenanceTicket.objects.filter(equipment=obj)
    return tickets.filter(status__in=OPEN_STATUSES)


def archive(obj):
    """
    Archive un client, un lieu ou un appareil, avec ce qu'il contient (lieux et appareils d'un
    client, appareils d'un lieu). Refusé tant qu'une intervention y est en attente, planifiée ou en
    cours : il faut d'abord la terminer, l'annuler ou la déplacer.
    """
    blockers = deletion_blockers(obj, 'archive')
    if blockers:
        raise ArchiveError(" ".join(blockers))
    count = open_tickets(obj).count()
    if count:
        raise ArchiveError(ngettext(
            "Archivage impossible : %(count)s intervention est encore en attente, planifiée ou en cours. "
            "Terminez-la ou annulez-la d'abord.",
            "Archivage impossible : %(count)s interventions sont encore en attente, planifiées ou en cours. "
            "Terminez-les ou annulez-les d'abord.",
            count,
        ) % {'count': count})
    with transaction.atomic():
        tracked_update(_equipments(obj), is_active=False)
        if isinstance(obj, Client):
            tracked_update(obj.buildings.all(), is_active=False)
        obj.is_active = False
        obj.save(update_fields=['is_active'])


def restore(obj):
    """
    Réactive un client, un lieu ou un appareil, seul : ses lieux ou appareils archivés restent
    archivés et se réactivent un par un. Refusé si son client ou son lieu est encore archivé.
    """
    if isinstance(obj, Building) and not obj.client.is_active:
        raise ArchiveError(_("Réactivez d'abord le client de ce lieu."))
    if isinstance(obj, Equipment) and not obj.building.is_active:
        raise ArchiveError(_("Réactivez d'abord le lieu de cet appareil."))
    obj.is_active = True
    obj.save(update_fields=['is_active'])


# --- Statut commercial : lead → prospect → client ------------------------------------------

# Bascules manuelles depuis la fiche : statut de départ → statuts atteignables.
# Le passage en client n'y figure pas : il vient d'un devis accepté (make_client) ou d'une création directe.
MANUAL_TRANSITIONS = {
    'lead': ('prospect', 'abandoned'),
    'prospect': ('lost',),
    'lost': ('prospect',),
    'abandoned': ('lead',),
}


class StatusError(Exception):
    """Bascule de statut refusée ; le message est destiné à l'utilisateur."""


def _set_status(client, status):
    client.status = status
    client.status_changed_at = timezone.now()
    client.save(update_fields=['status', 'status_changed_at'])


def change_status(client, status):
    """Bascule manuelle (fiche du lead ou du prospect), limitée à MANUAL_TRANSITIONS."""
    if status not in MANUAL_TRANSITIONS.get(client.status, ()):
        raise StatusError(_("Cette bascule de statut n'est pas permise."))
    _set_status(client, status)


def make_prospect(client):
    """
    Une visite (ou un devis) est préparée pour ce contact : un lead, un perdu ou un abandonné devient
    prospect. Un prospect ou un client ne change pas. Appelé par les modules (visite de chantier, devis).
    """
    if client.status in ('lead', 'lost', 'abandoned'):
        _set_status(client, 'prospect')
    return client


@transaction.atomic
def make_client(client):
    """
    Premier devis accepté : le contact devient client et reçoit son numéro (CL-0001), une seule fois.
    Un client reste client. Appelé par le module Devis.
    """
    client = Client.objects.select_for_update().get(pk=client.pk)
    if client.status != 'client':
        _set_status(client, 'client')   # save() donne le numéro
    return client
