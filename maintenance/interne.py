"""
Fichier : interne.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : API interne du Core pour les modules : types d'intervention. Un module n'importe que ce fichier
              (jamais les modèles) ; il reçoit des dictionnaires simples et garde les codes.
"""

from django.db.models import Max

from .models import TicketType, ticket_types


def _type(ticket_type):
    return {'code': ticket_type.code, 'label': ticket_type.label, 'color': ticket_type.color,
            'selectable': ticket_type.selectable, 'allows_overlap': ticket_type.allows_overlap,
            'module': ticket_type.module, 'is_active': ticket_type.is_active}


def type_intervention(code, label_fr, label_nl='', label_en='', color='#94a3b8', selectable=False,
                      allows_overlap=False, module='', label_ar=''):
    """
    Type d'intervention d'un module : créé s'il n'existe pas (non proposé dans l'écran Intervention par défaut,
    en fin de liste), sinon laissé tel quel : les réglages de l'admin (libellés, couleur, ordre, actif) gagnent.
    Renvoie le type.
    """
    ticket_type = TicketType.objects.filter(code=code).first()
    if ticket_type is None:
        position = (TicketType.objects.aggregate(m=Max('position'))['m'] or 0) + 10
        ticket_type = TicketType.objects.create(
            code=code, label_fr=label_fr, label_nl=label_nl, label_en=label_en, label_ar=label_ar, color=color,
            selectable=selectable, allows_overlap=allows_overlap, module=module, position=position)
    return _type(ticket_type)


def types_intervention(active_only=True):
    """Types d'intervention dans l'ordre des Paramètres, libellés dans la langue de l'utilisateur."""
    types = sorted(ticket_types().values(), key=lambda t: (t.position, t.pk))
    return [_type(t) for t in types if t.is_active or not active_only]
