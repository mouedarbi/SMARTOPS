"""
Fichier : interne.py
Projet : SMARTOPS (Core Application)
Application : notifications
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : API interne des notifications pour le Core et les modules : notifier des utilisateurs (ids). La page
              ouverte les récupère toutes les 15 secondes et les affiche (cloche, bulle en haut à droite).
"""

from .models import Notification

MAX_BODY = 500


def retirer(url, sauf=()):
    """Retire les notifications qui mènent à `url` (page disparue ou plus accessible), sauf celles des ids `sauf`."""
    Notification.objects.filter(url=url).exclude(user_id__in=sauf).delete()


def notifier(user_ids, title, body='', url='', image_url='', kind='', module=''):
    """Une notification par utilisateur (ids) ; `url` peut être un dict {user_id: url} (lien propre à chacun)."""
    rows = []
    for user_id in {u for u in user_ids if u}:
        link = url.get(user_id, '') if isinstance(url, dict) else url
        rows.append(Notification(user_id=user_id, title=title[:255], body=(body or '')[:MAX_BODY], url=link[:500],
                                 image_url=image_url[:500], kind=kind[:50], module=module[:50]))
    Notification.objects.bulk_create(rows)
    return len(rows)
