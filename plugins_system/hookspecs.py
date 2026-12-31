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
        """
        Entrées de la barre latérale : [{'label', 'url', 'icon', 'permission' (facultatif)}]. `permission` : une
        permission « app_label.codename » ou une liste de permissions, toutes exigées ; l'entrée n'est montrée qu'à
        qui les a (compte actif et non supprimé). Sans `permission`, l'entrée est visible de tous.
        """

    @hookspec
    def register_dashboard_widgets(self, request):
        """
        Droplets du tableau de bord : un résumé du module (chiffres, éléments à traiter, lien vers ses pages).
        Retourne une liste : {'title': str, 'icon': 'la-…', 'template': 'paquet/_droplet.html', 'context': dict,
        'url': str (facultatif : lien « Ouvrir »), 'wide': bool (facultatif : deux colonnes), 'order': int
        (facultatif, 100 par défaut), 'key': str (facultatif : identifiant stable du droplet dans le module,
        'main' par défaut), 'default': bool (facultatif : affiché tant que l'administrateur n'a rien choisi,
        True par défaut), 'permission': str ou liste (facultatif : droplet montré seulement à qui a ces permissions,
        comme une entrée de menu)}. Le gabarit reçoit `request` et les clés de `context` ; `context` peut être une fonction
        sans argument, appelée seulement si le droplet est affiché. L'administrateur choisit les droplets affichés
        dans Paramètres > Modules.
        """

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
        'context': dict, 'order': int (facultatif, 100 par défaut), 'permission': str ou liste (facultatif : bloc
        montré seulement à qui a ces permissions)}. Le gabarit reçoit `obj`, `request`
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

    @hookspec
    def on_work_period(self, period, event):
        """
        Session d'un membre d'une intervention d'équipe : `event` 'started' (période ouverte) ou 'ended'
        (période fermée). `period.member.ticket`, `period.member.technician`. Après validation de la transaction.
        """

    @hookspec
    def validate_ticket_action(self, ticket, action, user, details):
        """
        Veto d'un module avant une action sur un ticket ; retourne une liste de messages bloquants
        (vide ou None : rien ne bloque). `action` : 'start', 'close' (details['final_status'] : 'done' ou
        'to_reschedule'), 'cancel', 'assign' (details['technicians'] : techniciens choisis).
        `user` peut être None (action système).
        """

    @hookspec
    def extend_ticket_api(self, ticket, request):
        """
        Données du module ajoutées au ticket dans l'API (application mobile) : un dictionnaire
        sérialisable en JSON, placé dans `modules[<nom du paquet>]`. `request` peut être None.
        """

    # --- SUPPRESSIONS ---

    @hookspec
    def deletion_blockers(self, obj, action):
        """
        Veto d'un module avant de supprimer ou d'archiver un objet du Core qu'il référence ; retourne une
        liste de messages bloquants. `obj` : Client, Building, Equipment, MaintenanceTicket ou Technician ;
        `action` : 'archive', 'delete' ou 'deactivate' (technicien désactivé ou qui change de rôle).
        """

    # --- TÂCHES ET PARAMÈTRES ---

    @hookspec
    def register_periodic_tasks(self):
        """Tâches périodiques (pas encore appelé par le Core)."""

    @hookspec
    def register_settings_tabs(self):
        """Onglets de paramètres (pas encore appelé par le Core)."""
