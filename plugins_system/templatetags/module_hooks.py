"""
Fichier : module_hooks.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Balises de gabarit des modules : blocs de fiche ({% module_panels %}), droplets du tableau
              de bord ({% module_dashboard %}, disposition sur mesure ; {% module_droplets %}) et champs ajoutés aux formulaires ({% module_form_fields %}).
"""

import logging

from django import template
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

from plugins_system.context_processors import visible_to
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
    user = getattr(request, 'user', None)
    panels = [p for p in panels if visible_to(p, user)]  # clé `permission` facultative, comme les menus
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


def shown_droplets(request):
    """Droplets affichés (choix de Paramètres > Modules), rendus et triés par `order` : [{'id', 'droplet', 'html'}].
    `id` = « module:clé », repère du droplet dans la disposition du tableau de bord."""
    try:
        from licensing.models import Plugin
        plugins = {p.python_path: p for p in Plugin.objects.all()}
    except Exception:
        plugins = {}
    found = []
    user = getattr(request, 'user', None)
    for name, droplet in droplets_by_module(request):
        if not visible_to(droplet, user):
            continue  # clé `permission` facultative, comme les menus
        plugin = plugins.get(name)
        if plugin is None or plugin.droplet_shown(droplet['key'], droplet['default']):
            found.append((name, droplet))
    rendered = []
    for name, droplet in sorted(found, key=lambda item: item[1].get('order', 100)):
        try:
            data = droplet.get('context') or {}
            # Contenu calculé seulement pour un droplet affiché.
            if callable(data):
                data = data()
            body = render_to_string(droplet['template'], data, request=request)
        except Exception:
            logger.exception("Droplet de module illisible (%s), ignoré.", droplet.get('template'))
            continue
        rendered.append({'id': f"{name}:{droplet['key']}", 'droplet': droplet,
                         'html': render_to_string('plugins_system/_droplet.html', {'droplet': droplet, 'body': body},
                                                  request=request)})
    return rendered


def dashboard_rows(droplets, layout):
    """Rangées du tableau de bord : la disposition enregistrée (droplets absents ou masqués ignorés), puis les droplets
    pas encore placés répartis dans une dernière rangée de 3 colonnes. [{'cols': n, 'cells': [[droplet, ...], ...]}]."""
    by_id = {d['id']: d for d in droplets}
    placed = set()
    rows = []
    for row in (layout or {}).get('rows', []):
        cols = row.get('cols') if row.get('cols') in (1, 2, 3) else 3
        cells = [[] for _ in range(cols)]
        for index, ids in enumerate((row.get('cells') or [])[:cols]):
            for droplet_id in ids:
                if droplet_id in by_id and droplet_id not in placed:
                    cells[index].append(by_id[droplet_id])
                    placed.add(droplet_id)
        rows.append({'cols': cols, 'cells': cells})
    rest = [d for d in droplets if d['id'] not in placed]
    if rest:
        cells = [[], [], []]
        for index, droplet in enumerate(rest):
            cells[index % 3].append(droplet)
        rows.append({'cols': 3, 'cells': cells})
    return rows


def clean_layout(data):
    """Disposition envoyée par le navigateur, nettoyée : 30 rangées au plus, 1 à 3 colonnes, repères uniques."""
    rows, seen = [], set()
    for row in (data.get('rows') if isinstance(data, dict) else None) or []:
        if not isinstance(row, dict) or len(rows) >= 30:
            continue
        cols = row.get('cols') if row.get('cols') in (1, 2, 3) else 3
        cells = []
        for ids in (row.get('cells') if isinstance(row.get('cells'), list) else [])[:cols]:
            cell = []
            for droplet_id in ids if isinstance(ids, list) else []:
                if isinstance(droplet_id, str) and 0 < len(droplet_id) <= 200 and droplet_id not in seen:
                    seen.add(droplet_id)
                    cell.append(droplet_id)
            cells.append(cell)
        cells += [[] for _ in range(cols - len(cells))]
        rows.append({'cols': cols, 'cells': cells})
    return {'rows': rows}


@register.simple_tag(takes_context=True)
def module_droplets(context):
    """Droplets affichés des modules actifs, à la suite, triés par `order` (vide sans module)."""
    return mark_safe(''.join(d['html'] for d in shown_droplets(context.get('request'))))


@register.inclusion_tag('plugins_system/_dashboard.html', takes_context=True)
def module_dashboard(context):
    """Zone des droplets du tableau de bord, selon la disposition enregistrée ; outils de disposition avec
    system.change_dashboard_layout."""
    from accounts import permissions as perms
    request = context.get('request')
    from system.models import SystemConfiguration
    droplets = shown_droplets(request)
    user = getattr(request, 'user', None)
    return {'request': request, 'rows': dashboard_rows(droplets, SystemConfiguration.get_instance().dashboard_layout),
            'has_droplets': bool(droplets),
            'can_edit': bool(user) and perms.has_permissions(user, (perms.DASHBOARD_LAYOUT_CHANGE,))}


@register.inclusion_tag('plugins_system/_form_fields.html')
def module_form_fields(form):
    """Champs ajoutés au formulaire par les modules (vide sans module)."""
    return {'fields': getattr(form, 'module_fields', [])}
