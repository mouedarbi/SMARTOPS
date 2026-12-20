"""
Fichier : module_hooks.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Balises de gabarit des modules : blocs de fiche ({% module_panels %}), droplets du tableau
              de bord ({% module_droplets %}) et champs ajoutés aux formulaires ({% module_form_fields %}).
"""

import logging

from django import template
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

from plugins_system.hooks import call_hook, collect

logger = logging.getLogger(__name__)
register = template.Library()

# Appli web technicien : cartes au style de l'appli ; ailleurs : cartes de la gestion.
PANEL_WRAPPERS = {'technician_ticket': 'plugins_system/_panel_technician.html',
                  'ticket': 'plugins_system/_panel_card.html',
                  ('ticket', 'side'): 'plugins_system/_panel_inline.html',
                  ('ticket', 'context'): 'plugins_system/_panel_context.html',
                  # Vue d'ensemble d'un chantier : indicateurs (bandeau), travail (colonne large), contexte.
                  ('chantier', 'kpi'): 'plugins_system/_panel_bare.html',
                  ('chantier', 'main'): 'plugins_system/_panel_card.html',
                  ('chantier', 'side'): 'plugins_system/_panel_card.html'}


@register.simple_tag(takes_context=True)
def module_panels(context, target, obj, zone=None):
    """
    Blocs des modules actifs pour la fiche `target` de `obj`, triés par `order`. Une fiche peut passer
    `zone` : 'main' (le travail à faire, pleine largeur), 'side' (encart compact) 'context' (un élément de la
    ligne de contexte de l'en-tête) ou 'kpi' (un indicateur du bandeau d'un chantier) ; un bloc choisit sa zone par sa clé
    `zone` (par défaut 'side'). Sans `zone`, tous les blocs. Un bloc `zone: 'bare'` n'est jamais habillé.
    """
    request = context.get('request')
    panels = collect('register_detail_panels', target=target, obj=obj, request=request)
    if zone:
        panels = [p for p in panels if p.get('zone', 'side') == zone]
    html = []
    for panel in sorted(panels, key=lambda p: p.get('order', 100)):
        try:
            body = render_to_string(panel['template'], {**panel.get('context', {}), 'obj': obj}, request=request)
        except Exception:
            logger.exception("Bloc de module illisible (%s), ignoré.", panel.get('template'))
            continue
        if panel.get('zone') == 'bare':  # le module fournit lui-même son cadre (ex. : explorateur du relevé)
            wrapper = 'plugins_system/_panel_bare.html'
        else:
            wrapper = PANEL_WRAPPERS.get((target, zone)) or PANEL_WRAPPERS.get(target, 'plugins_system/_panel.html')
        html.append(render_to_string(wrapper,
                                     {'panel': panel, 'body': body}, request=request))
    return mark_safe(''.join(html))


def droplets_by_module(request):
    """Droplets proposés par les modules actifs : [(nom du module, droplet)], `key` et `default` complétés."""
    found = []
    for name, result in call_hook('register_dashboard_widgets', request=request):
        for droplet in (result if isinstance(result, (list, tuple)) else [result]):
            if isinstance(droplet, dict):
                droplet.setdefault('key', 'main')
                droplet.setdefault('default', True)
                found.append((name, droplet))
    return found


@register.simple_tag(takes_context=True)
def module_droplets(context):
    """Droplets affichés des modules actifs pour le tableau de bord, triés par `order` (vide sans module)."""
    request = context.get('request')
    html = []
    # Choix de l'administrateur (Paramètres > Modules) : module affiché, puis droplet par droplet.
    try:
        from licensing.models import Plugin
        plugins = {p.python_path: p for p in Plugin.objects.all()}
    except Exception:
        plugins = {}
    droplets = []
    for name, droplet in droplets_by_module(request):
        plugin = plugins.get(name)
        if plugin is None or plugin.droplet_shown(droplet['key'], droplet['default']):
            droplets.append(droplet)
    for droplet in sorted(droplets, key=lambda d: d.get('order', 100)):
        try:
            data = droplet.get('context') or {}
            # Contenu calculé seulement pour un droplet affiché.
            if callable(data):
                data = data()
            body = render_to_string(droplet['template'], data, request=request)
        except Exception:
            logger.exception("Droplet de module illisible (%s), ignoré.", droplet.get('template'))
            continue
        html.append(render_to_string('plugins_system/_droplet.html', {'droplet': droplet, 'body': body}, request=request))
    return mark_safe(''.join(html))


@register.inclusion_tag('plugins_system/_form_fields.html')
def module_form_fields(form):
    """Champs ajoutés au formulaire par les modules (vide sans module)."""
    return {'fields': getattr(form, 'module_fields', [])}
