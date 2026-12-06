"""
Fichier : hookspecs.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 2.0
Description : Spécifications des points d'entrée (hooks) des modules premium.
              Le Core les appelle par plugins_system.hooks.call_hook / collect : seuls les modules
              actifs répondent, et un module en erreur est ignoré sans casser le Core.
"""

import pluggy

hookspec = pluggy.HookspecMarker("smartops")


class SmartOpsHookSpecs:
    """Hooks disponibles pour étendre SMARTOPS. Un module n'implémente que ceux dont il a besoin."""

    # --- NAVIGATION ---

    @hookspec
    def register_menu_items(self):
        """Entrées de la barre latérale : [{'label', 'url', 'icon'}]."""

    @hookspec
    def register_dashboard_widgets(self):
        """Widgets du tableau de bord (pas encore appelé par le Core)."""

    @hookspec
    def enrich_template_context(self, context, request):
        """Variables globales des gabarits (pas encore appelé par le Core)."""

    # --- FICHES ET FORMULAIRES ---

    @hookspec
    def register_detail_panels(self, target, obj, request):
        """
        Blocs ajoutés à une fiche du Core. `target` : 'client', 'building', 'equipment', 'technician',
        'ticket' (fiche de gestion) ou 'technician_ticket' (appli web technicien) ; `obj` : l'objet affiché.
        Retourne une liste de blocs : {'title': str, 'icon': 'la-…', 'template': 'paquet/_bloc.html',
        'context': dict, 'order': int (facultatif, 100 par défaut)}. Le gabarit reçoit `obj`, `request`
        et les clés de `context`.
        """

    @hookspec
    def extend_form(self, form_name, form):
        """
        Ajoute des champs à un formulaire du Core, dans `form.fields`, avant validation. `form_name` :
        'ticket', 'client', 'building' ou 'equipment' ; `form.instance` est l'objet modifié (pk None
        à la création). Les champs ajoutés sont affichés après ceux du Core et validés avec eux.
        Nommer les champs avec le préfixe du module pour éviter les collisions.
        """

    @hookspec
    def form_saved(self, form_name, form, instance):
        """Après l'enregistrement du formulaire : le module enregistre ses champs (`form.cleaned_data`)."""

    # --- TICKETS ---

    @hookspec
    def on_ticket_created(self, ticket):
        """Après la création d'un ticket, une fois la transaction validée."""

    @hookspec
    def on_ticket_status_change(self, ticket, old_status, new_status):
        """Après un changement de statut d'un ticket, une fois la transaction validée."""

    # --- TÂCHES ET PARAMÈTRES ---

    @hookspec
    def register_periodic_tasks(self):
        """Tâches périodiques (pas encore appelé par le Core)."""

    @hookspec
    def register_settings_tabs(self):
        """Onglets de paramètres (pas encore appelé par le Core)."""
