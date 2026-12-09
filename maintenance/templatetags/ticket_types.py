"""
Fichier : ticket_types.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Balises de gabarit des types d'intervention (table TicketType) : couleurs des tuiles des plannings,
              légende, pastille d'un ticket.
"""

from django import template
from django.utils.html import format_html, format_html_join

from maintenance.models import ticket_types

register = template.Library()


@register.simple_tag
def ticket_type_styles():
    """Couleur du bandeau des tuiles de chaque type : .smo-type-<code> { --smo-band: <couleur> }."""
    rules = format_html_join('\n', '    .smo-type-{} {{ --smo-band: {}; }}',
                             ((t.code, t.color) for t in ticket_types().values()))
    return format_html('<style>\n{}\n</style>', rules)


@register.simple_tag
def active_ticket_types():
    """Types actifs, dans l'ordre des Paramètres (légende des plannings)."""
    return sorted((t for t in ticket_types().values() if t.is_active), key=lambda t: (t.position, t.pk))


@register.simple_tag
def ticket_type_badge(ticket):
    """Pastille du type d'un ticket, à sa couleur."""
    return format_html(
        '<span class="px-3 py-1 rounded-full text-[10px] font-black uppercase tracking-widest text-slate-700 '
        'border" style="background-color: {}26; border-color: {};">{}</span>',
        ticket.type_color, ticket.type_color, ticket.get_type_display())
