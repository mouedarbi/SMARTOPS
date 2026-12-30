"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : notifications
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Fil des notifications de l'utilisateur connecté (JSON, interrogé toutes les 15 s) et lecture.
              Connexion seule : chacun ne voit et ne marque que les siennes.
"""

from django.http import JsonResponse
from django.utils import timezone
from django.utils.timesince import timesince
from django.views.decorators.http import require_POST

from accounts.permissions import login_only

from .models import Notification

LATEST = 15


def _item(notification):
    return {'id': notification.pk, 'title': notification.title, 'body': notification.body, 'url': notification.url,
            'image': notification.image_url, 'read': notification.read_at is not None,
            'at': timezone.localtime(notification.created_at).strftime('%d/%m %H:%M'),
            'ago': timesince(notification.created_at).split(',')[0]}


@login_only
def feed(request):
    """Non lus, dernières notifications et nouvelles depuis `after` (id) pour les bulles."""
    mine = Notification.objects.filter(user=request.user)
    try:  # sans `after` (premier appel de la page) : pas de bulle pour l'existant
        after = int(request.GET['after']) if 'after' in request.GET else None
    except ValueError:
        after = None
    new = list(mine.filter(pk__gt=after, read_at__isnull=True).order_by('pk')[:5]) if after is not None else []
    latest = list(mine[:LATEST])
    return JsonResponse({'unread': mine.filter(read_at__isnull=True).count(),
                         'last_id': latest[0].pk if latest else 0,
                         'new': [_item(n) for n in new], 'latest': [_item(n) for n in latest]})


@login_only
@require_POST
def mark_read(request):
    """Marque lues une notification (`id`) ou toutes."""
    mine = Notification.objects.filter(user=request.user, read_at__isnull=True)
    if request.POST.get('id'):
        mine = mine.filter(pk=request.POST['id'])
    mine.update(read_at=timezone.now())
    return JsonResponse({'unread': Notification.objects.filter(user=request.user, read_at__isnull=True).count()})
