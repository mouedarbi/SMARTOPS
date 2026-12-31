"""
Fichier : forms.py
Projet : SMARTOPS (Core Application)
Application : maintenance
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Formulaires pour la gestion de la maintenance.
"""

from itertools import groupby

from django import forms
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from datetime import timedelta, time
from .models import (ASSIGNABLE_TECHNICIANS, InterventionPhoto, MaintenanceTicket, Technician, TicketType, ticket_type_allows_overlap,
                     ticket_types)
from .services import NOT_STARTED, find_schedule_conflict, schedule_conflict_message
from .team import set_team

from inventory.models import Client, Building, Equipment
from plugins_system.forms import ModuleFormMixin
from plugins_system.hooks import ticket_action_blockers


def _equipment_choices_by_type(queryset):
    """Regroupe les équipements par type (optgroups), tri croissant sur le type puis le nom."""
    queryset = queryset.select_related('equipment_type').order_by('equipment_type__name', 'name')
    return [
        (type_name, [(e.id, str(e)) for e in items])
        for type_name, items in groupby(queryset, key=lambda e: e.equipment_type.name)
    ]


class MaintenanceTicketForm(ModuleFormMixin, forms.ModelForm):
    """
    Création et planification d'un ticket : client, lieu et équipement en cascade,
    technicien, date, créneau de début et durée (en heure locale).
    """
    module_form_name = 'ticket'
    # Choix pour les créneaux horaires
    TIME_SLOTS = [(time(h, m).strftime('%H:%M'), f"{h:02d}:{m:02d}") for h in range(7, 20) for m in (0, 30)]
    
    # Champs de filtrage (non-persistés directement mais utilisés pour le UI)
    client = forms.ModelChoiceField(
        queryset=Client.objects.filter(is_active=True, status__in=('client', 'prospect')),
        required=False,
        label=_("Filtrer par Client"),
        widget=forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 bg-white text-slate-900 shadow-sm'})
    )
    # Lieu de l'intervention (enregistré sur le ticket, obligatoire) ; il filtre la liste des équipements.
    building = forms.ModelChoiceField(
        queryset=Building.objects.none(),
        label=_("Lieu"),
        widget=forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 bg-white text-slate-900 shadow-sm'})
    )

    # Choix pour les durées
    DURATION_CHOICES = [
        (3600, _('1 heure')),
        (5400, '1h30'),
        (7200, _('2 heures')),
        (10800, _('3 heures')),
        (14400, _('4 heures')),
        (18000, _('5 heures')),
        (21600, _('6 heures')),
        (25200, _('7 heures')),
        (28800, _('8 heures')),
        (32400, _('9 heures')),
        (36000, _('10 heures')),
    ]

    planned_date = forms.DateField(
        label=_("Date de l'intervention"),
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date', 'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 transition shadow-sm'}
        ),
    )
    start_time_slot = forms.ChoiceField(
        label=_("Heure de début"),
        choices=TIME_SLOTS,
        widget=forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 transition shadow-sm'}),
    )
    duration_seconds = forms.TypedChoiceField(
        label=_("Durée estimée"),
        choices=DURATION_CHOICES,
        coerce=int,
        initial=5400,
        widget=forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 transition shadow-sm'}),
    )

    # Intervention d'équipe : plusieurs techniciens, chacun avec sa session (voir maintenance/team.py).
    team = forms.ModelMultipleChoiceField(
        queryset=Technician.objects.none(),
        required=False,
        label=_("Équipe"),
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = MaintenanceTicket
        # Le statut est fixé par le système (voir MaintenanceTicket.save()).
        fields = ['building', 'equipment', 'kind', 'technician', 'type', 'description']
        widgets = {
            'kind': forms.RadioSelect,
            'equipment': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 shadow-sm'}),
            'technician': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 transition shadow-sm'}),
            'type': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 transition shadow-sm'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white text-slate-900 shadow-sm', 'rows': 4}),
        }

    # Champs modifiables selon l'écran, pour un ticket « Planifié » :
    # « Modifier » ne touche qu'à la description, « Réassigner » au technicien et au créneau.
    # Message d'avertissement quand une urgence chevauche le planning (renseigné par clean()).
    overlap_warning = None

    EDITABLE_FIELDS = {
        'description': {'description'},
        'reassign': {'technician', 'team', 'planned_date', 'start_time_slot', 'duration_seconds'},
    }

    # Champs qui assignent l'intervention : modifiables seulement avec maintenance.assign_ticket.
    ASSIGNMENT_FIELDS = ('kind', 'technician', 'team')

    def __init__(self, *args, mode=None, ticket_types=None, can_assign=True, **kwargs):
        """
        `ticket_types` : codes des types permis (ex. : ['works'] pour les travaux d'un chantier, écran d'un
        module). Sans lui : les types actifs proposés dans l'écran Intervention, plus celui du ticket.
        `can_assign` : faux pour qui n'a pas le droit d'assigner ; le technicien, l'équipe et le genre
        d'intervention restent alors ceux du ticket (aucun à la création).
        """
        super().__init__(*args, **kwargs)
        self._set_type_choices(ticket_types)
        # Pas d'intervention sans consigne pour le technicien (aussi vérifié par le navigateur).
        self.fields['description'].required = True
        # Sans choix (anciens écrans, API) : intervention individuelle.
        self.fields['kind'].required = False
        if mode:
            for name, field in self.fields.items():
                if name not in self.EDITABLE_FIELDS[mode]:
                    field.disabled = True
                    field.required = False
        if not can_assign:
            for name in self.ASSIGNMENT_FIELDS:
                self.fields[name].disabled = True
                self.fields[name].required = False

        # Technicien facultatif : sans lui le ticket est « En attente », avec lui « Planifié ».
        # Nom suivi de l'identifiant de connexion du technicien, ex. « Nicolas Martin (nmartin) ».
        technician_field = self.fields['technician']
        # Techniciens assignables seulement ; le technicien déjà assigné reste affiché.
        technician_field.queryset = technician_field.queryset.filter(
            ASSIGNABLE_TECHNICIANS | Q(pk=self.instance.technician_id)
        ).select_related('user')
        technician_field.label_from_instance = lambda technician: f"{technician} ({technician.user.username})"

        # Équipe : techniciens assignables ; ceux déjà dans l'équipe restent affichés.
        current_team = list(self.instance.members.values_list('technician_id', flat=True)) if self.instance.pk else []
        team_field = self.fields['team']
        team_field.queryset = Technician.objects.filter(
            ASSIGNABLE_TECHNICIANS | Q(pk__in=current_team)
        ).select_related('user').order_by('user__first_name', 'user__last_name', 'user__username')
        team_field.label_from_instance = technician_field.label_from_instance
        team_field.initial = current_team

        # 1. État par défaut (vide)
        self.fields['equipment'].queryset = Equipment.objects.none()
        self.fields['equipment'].choices = [('', _('--- Choisir un équipement ---'))]

        # 1.bis Sécurité : Si l'intervention est en cours ou terminée, on verrouille la planification et le statut
        if self.instance and self.instance.pk:
            if self.instance.status in ['in_progress', 'done', 'canceled', 'to_reschedule']:
                # On verrouille TOUT pour éviter les incohérences avec le terrain
                for field_name in self.fields:
                    self.fields[field_name].disabled = True
                    self.fields[field_name].required = False
        if self.instance and self.instance.pk and self.instance.building_id:
            building = self.instance.building
            client = building.client
            
            # Client (Lecture seule dans template, mais on garde la logique)
            self.fields['client'].initial = client
            
            # Peupler les lieux
            # Lieux et appareils actifs ; ceux du ticket restent affichés même archivés.
            self.fields['client'].queryset = Client.objects.filter(
                Q(is_active=True, status__in=('client', 'prospect')) | Q(pk=client.pk))
            self.fields['building'].queryset = Building.objects.filter(Q(is_active=True) | Q(pk=building.pk), client=client)
            self.fields['building'].initial = building
            
            # Peupler Équipements (groupés par type, tri croissant)
            self.fields['equipment'].queryset = Equipment.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.equipment_id), building=building)
            self.fields['equipment'].choices = _equipment_choices_by_type(self.fields['equipment'].queryset)
            self.fields['equipment'].initial = self.instance.equipment

            if self.instance.planned_start:
                # Heure locale : les champs sont réenregistrés en heure locale (voir clean()).
                local_start = timezone.localtime(self.instance.planned_start)
                self.fields['planned_date'].initial = local_start.strftime('%Y-%m-%d')
                self.fields['start_time_slot'].initial = local_start.strftime('%H:%M')
                if self.instance.planned_end:
                    diff = (self.instance.planned_end - self.instance.planned_start).total_seconds()
                    # On cherche la durée la plus proche
                    closest = min([c[0] for c in self.DURATION_CHOICES], key=lambda x: abs(x - diff))
                    self.fields['duration_seconds'].initial = int(closest)
        
        # 3. Validation dynamique pour le formulaire POST (Ajax)
        if self.data.get('building'):
            try:
                building_id = int(self.data.get('building'))
                self.fields['equipment'].queryset = Equipment.objects.filter(
                    Q(is_active=True) | Q(pk=self.instance.equipment_id), building_id=building_id)
                self.fields['equipment'].choices = _equipment_choices_by_type(self.fields['equipment'].queryset)
            except (ValueError, TypeError):
                pass
        
        if self.data.get('client'):
            try:
                client_id = int(self.data.get('client'))
                self.fields['building'].queryset = Building.objects.filter(is_active=True, client_id=client_id)
            except (ValueError, TypeError):
                pass
        elif self.data.get('building') and not self.fields['building'].disabled:
            # Lieu envoyé sans client : lieux actifs (et celui du ticket).
            self.fields['building'].queryset = Building.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.building_id))

    def _set_type_choices(self, codes):
        """Liste des types d'intervention (table TicketType) ; types qui peuvent chevaucher le planning."""
        types = list(ticket_types().values())
        current = self.instance.type if self.instance.pk else None
        if codes is not None:
            chosen = [t for t in types if t.code in codes and t.is_active]
        else:
            chosen = [t for t in types if (t.is_active and t.selectable) or t.code == current]
        chosen.sort(key=lambda t: (t.position, t.pk))
        field = self.fields['type']
        self.fields['type'] = forms.ChoiceField(
            choices=[(t.code, t.label) for t in chosen], label=field.label, widget=field.widget,
            initial=current or (chosen[0].code if chosen else None))
        # Pour le planning de l'écran (créneau orange au lieu de rouge).
        self.overlap_types = [t.code for t in types if t.allows_overlap]

    def clean(self):
        """
        Calcule le début et la fin prévus (heure locale) et refuse un conflit de
        planning avec une autre intervention du même technicien, sauf pour une urgence :
        elle peut chevaucher le planning (avertissement dans `overlap_warning`).
        """
        cleaned_data = super().clean()
        self.overlap_warning = None
        building, equipment = cleaned_data.get('building'), cleaned_data.get('equipment')
        if building and equipment and equipment.building_id != building.pk:
            self.add_error('equipment', _("Cet équipement n'appartient pas au lieu choisi."))
        planned_date = cleaned_data.get('planned_date')
        start_time_str = cleaned_data.get('start_time_slot')
        duration_sec = cleaned_data.get('duration_seconds')
        if not (planned_date and start_time_str and duration_sec):
            return cleaned_data

        start = timezone.make_aware(timezone.datetime.combine(planned_date, time.fromisoformat(start_time_str)))
        end = start + timedelta(seconds=duration_sec)
        cleaned_data['planned_start'], cleaned_data['planned_end'] = start, end

        if not cleaned_data.get('kind'):
            cleaned_data['kind'] = self.instance.kind or 'individual'
        # Équipe : pas de technicien unique. Individuelle : pas d'équipe.
        if cleaned_data.get('kind') == 'team':
            cleaned_data['technician'] = None
            technicians = list(cleaned_data.get('team') or [])
        else:
            cleaned_data['team'] = []
            technicians = [cleaned_data.get('technician')]

        # Conflit de planning : seulement pour une intervention pas encore démarrée, pour chaque technicien.
        if self.instance.status in NOT_STARTED:
            for technician in technicians:
                self._check_conflict(technician, start, end, cleaned_data.get('type'))
            # Veto des modules sur les techniciens choisis (ex. : technicien absent ce jour-là).
            chosen = [technician for technician in technicians if technician]
            if chosen:
                for message in ticket_action_blockers(self.instance, 'assign', technicians=chosen,
                                                      planned_start=start, planned_end=end):
                    self.add_error(None, message)
        return cleaned_data

    def _check_conflict(self, technician, start, end, ticket_type):
        """Refuse un conflit de planning du technicien ; une urgence passe avec un avertissement."""
        conflict = find_schedule_conflict(technician, start, end, exclude_pk=self.instance.pk)
        if conflict and ticket_type_allows_overlap(ticket_type):
            warning = _(
                "Urgence placée en chevauchement : %(conflict)s Les créneaux prévus ne bougent pas ; "
                "le décalage réel se lira dans les heures réelles."
            ) % {'conflict': schedule_conflict_message(conflict)}
            self.overlap_warning = f"{self.overlap_warning} {warning}" if self.overlap_warning else warning
        elif conflict:
            message = schedule_conflict_message(conflict)
            ticket_ref = f"#{conflict.pk}"
            before, after = message.split(ticket_ref, 1)
            self.add_error(None, format_html(
                '<strong>{}</strong> : {}<a href="{}" target="_blank" class="underline font-bold">{}</a>{}',
                _("Conflit de planning"), before, reverse('ticket_detail', args=[conflict.pk]), ticket_ref, after,
            ))

    def save(self, commit=True):
        """Enregistre le ticket avec le début et la fin prévus calculés par clean()."""
        instance = super().save(commit=False)
        instance.planned_start = self.cleaned_data['planned_start']
        instance.planned_end = self.cleaned_data['planned_end']
        if instance.is_team:
            instance.technician = None

        if commit:
            instance.save()
            if instance.is_team and not self.fields['team'].disabled:
                set_team(instance, self.cleaned_data.get('team') or [])
            elif not instance.is_team and instance.members.exists():
                set_team(instance, [])
            self.save_module_fields(instance)
        return instance

class TechnicianForm(forms.ModelForm):
    """
    Formulaire pour éditer le profil d'un technicien.
    """
    specialties_str = forms.CharField(
        label=_("Spécialités (séparées par des virgules)"),
        required=False,
        widget=forms.TextInput(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm', 'placeholder': _('Ex: Electrique, Hydraulique, Froid')})
    )

    class Meta:
        model = Technician
        fields = ['is_active']
        widgets = {
            'is_active': forms.CheckboxInput(attrs={'class': 'h-5 w-5 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['specialties_str'].initial = ", ".join(self.instance.specialties)

    def save(self, commit=True):
        """Enregistre le profil avec la liste des spécialités saisies."""
        instance = super().save(commit=False)
        # Conversion de la chaîne en liste
        spec_str = self.cleaned_data.get('specialties_str', '')
        instance.specialties = [s.strip() for s in spec_str.split(',') if s.strip()]
        if commit:
            instance.save()
        return instance


class InterventionPhotoForm(forms.ModelForm):
    """
    Ajout d'une photo d'intervention : le fichier doit être une image valide
    (extension et contenu vérifiés par l'ImageField).
    """
    class Meta:
        model = InterventionPhoto
        fields = ['image', 'caption']


class TicketTypeForm(forms.ModelForm):
    """Type d'intervention (Paramètres). Le code ne change plus une fois créé : les tickets le gardent."""
    INPUT = 'w-full p-3 border border-slate-200 rounded-xl'

    class Meta:
        model = TicketType
        fields = ['code', 'label_fr', 'label_nl', 'label_en', 'label_ar', 'color', 'position', 'selectable',
                  'allows_overlap', 'is_active']
        widgets = {'color': forms.TextInput(attrs={'type': 'color'}), 'label_ar': forms.TextInput(attrs={'dir': 'rtl'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault('class', 'w-5 h-5 rounded border-slate-300')
            elif field.widget.attrs.get('type') == 'color':
                field.widget.attrs.setdefault('class', 'h-12 w-24 p-1 border border-slate-200 rounded-xl')
            else:
                field.widget.attrs.setdefault('class', self.INPUT)
        if self.instance.pk:
            self.fields['code'].disabled = True
