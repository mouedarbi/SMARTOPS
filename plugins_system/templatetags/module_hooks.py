"""
Fichier : module_hooks.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Balises de gabarit des modules : blocs de fiche ({% module_panels %}) et champs
              ajoutés aux formulaires ({% module_form_fields %}).
"""

import logging

from django import template
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

from plugins_system.hooks import collect

logger = logging.getLogger(__name__)
register = template.Library()

# Appli web technicien : cartes au style de l'appli ; ailleurs : cartes de la gestion.
PANEL_WRAPPERS = {'technician_ticket': 'plugins_system/_panel_technician.html'}


@register.simple_tag(takes_context=True)
def module_panels(context, target, obj):
    """Blocs des modules actifs pour la fiche `target` de `obj`, triés par `order`."""
    request = context.get('request')
    panels = collect('register_detail_panels', target=target, obj=obj, request=request)
    html = []
    for panel in sorted(panels, key=lambda p: p.get('order', 100)):
        try:
            body = render_to_string(panel['template'], {**panel.get('context', {}), 'obj': obj}, request=request)
        except Exception:
            logger.exception("Bloc de module illisible (%s), ignoré.", panel.get('template'))
            continue
        html.append(render_to_string(PANEL_WRAPPERS.get(target, 'plugins_system/_panel.html'),
                                     {'panel': panel, 'body': body}, request=request))
    return mark_safe(''.join(html))


@register.inclusion_tag('plugins_system/_form_fields.html')
def module_form_fields(form):
    """Champs ajoutés au formulaire par les modules (vide sans module)."""
    return {'fields': getattr(form, 'module_fields', [])}
