"""
Fichier : module_events.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Événements des tickets transmis aux modules premium (hooks on_ticket_created,
              on_ticket_status_change, on_work_period). Branchés sur les signaux des modèles : ils
              valent pour toutes les origines (web, appli technicien, API, hors-ligne), et partent
              après la validation de la transaction (un module ne voit jamais un état annulé).
"""

from functools import partial

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from plugins_system.hooks import call_hook

from .models import MaintenanceTicket, WorkPeriod


@receiver(pre_save, sender=MaintenanceTicket, dispatch_uid='module_events_ticket_status')
def remember_ticket_status(sender, instance, raw=False, **kwargs):
    """Retient le statut enregistré avant la modification (None à la création)."""
    if raw:
        return
    instance._status_before_save = (
        sender.objects.filter(pk=instance.pk).values_list('status', flat=True).first() if instance.pk else None)


@receiver(post_save, sender=MaintenanceTicket, dispatch_uid='module_events_ticket_saved')
def announce_ticket(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        transaction.on_commit(partial(call_hook, 'on_ticket_created', ticket=instance))
        return
    old_status = getattr(instance, '_status_before_save', None)
    if old_status is not None and old_status != instance.status:
        transaction.on_commit(partial(call_hook, 'on_ticket_status_change', ticket=instance,
                                      old_status=old_status, new_status=instance.status))


@receiver(pre_save, sender=WorkPeriod, dispatch_uid='module_events_period_before')
def remember_period_end(sender, instance, raw=False, **kwargs):
    if raw:
        return
    instance._ended_before_save = (
        sender.objects.filter(pk=instance.pk).values_list('ended_at', flat=True).first() if instance.pk else None)


@receiver(post_save, sender=WorkPeriod, dispatch_uid='module_events_period_saved')
def announce_work_period(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        transaction.on_commit(partial(call_hook, 'on_work_period', period=instance, event='started'))
    if instance.ended_at and getattr(instance, '_ended_before_save', None) is None:
        transaction.on_commit(partial(call_hook, 'on_work_period', period=instance, event='ended'))
