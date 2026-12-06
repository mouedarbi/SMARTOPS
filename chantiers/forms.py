"""
Fichier : forms.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Formulaires du chantier et de ses documents.
"""

from django import forms
from django.utils.translation import gettext_lazy as _

from inventory.models import Building, Client
from .models import (FIRE_RATINGS, Chantier, ChantierDocument, FirestopSystem, Position, StandardText,
                     SystemDocument, Zone)

INPUT = 'w-full p-3 border border-slate-200 rounded-xl'
# Documents acceptés : plans, cahiers des charges, photos, tableurs.
DOCUMENT_EXTENSIONS = ('pdf', 'png', 'jpg', 'jpeg', 'dwg', 'dxf', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'txt', 'zip')
MAX_DOCUMENT_SIZE = 50 * 1024 * 1024


class BuildingChoiceField(forms.ModelChoiceField):
    """Lieu affiché avec son propriétaire et sa ville : le lieu peut appartenir à un autre client."""
    def label_from_instance(self, building):
        city = f", {building.city}" if building.city else ""
        return f"{building.name}{city} ({building.client.name})"


class ChantierForm(forms.ModelForm):
    """Création et modification d'un chantier."""
    building = BuildingChoiceField(queryset=Building.objects.none(), label=_("Lieu"),
                                   widget=forms.Select(attrs={'class': INPUT}))

    class Meta:
        model = Chantier
        fields = ['name', 'client', 'building', 'site_contact_name', 'site_contact_phone', 'expert_name', 'bosec',
                  'planned_start', 'planned_end', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': INPUT}),
            'client': forms.Select(attrs={'class': INPUT}),
            'site_contact_name': forms.TextInput(attrs={'class': INPUT}),
            'site_contact_phone': forms.TextInput(attrs={'class': INPUT}),
            'expert_name': forms.TextInput(attrs={'class': INPUT}),
            'bosec': forms.CheckboxInput(attrs={'class': 'w-5 h-5 rounded'}),
            'planned_start': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': INPUT}),
            'planned_end': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': INPUT}),
            'description': forms.Textarea(attrs={'class': INPUT, 'rows': 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Clients et lieux actifs, plus ceux déjà choisis (un client archivé reste lisible sur son chantier).
        clients = Client.objects.filter(is_active=True)
        buildings = Building.objects.filter(is_active=True)
        if self.instance.pk:
            clients = clients | Client.objects.filter(pk=self.instance.client_id)
            buildings = buildings | Building.objects.filter(pk=self.instance.building_id)
        self.fields['client'].queryset = clients.order_by('name').distinct()
        self.fields['building'].queryset = buildings.select_related('client').order_by('name').distinct()


class ChantierDocumentForm(forms.ModelForm):
    """Ajout d'un document au chantier."""
    class Meta:
        model = ChantierDocument
        fields = ['title', 'file']
        widgets = {
            'title': forms.TextInput(attrs={'class': INPUT}),
            'file': forms.ClearableFileInput(attrs={'class': 'w-full text-sm'}),
        }

    def clean_file(self):
        upload = self.cleaned_data['file']
        extension = upload.name.rsplit('.', 1)[-1].lower() if '.' in upload.name else ''
        if extension not in DOCUMENT_EXTENSIONS:
            raise forms.ValidationError(_("Type de fichier non accepté (%(types)s).") % {
                'types': ', '.join(DOCUMENT_EXTENSIONS)})
        if upload.size > MAX_DOCUMENT_SIZE:
            raise forms.ValidationError(_("Fichier trop volumineux (50 Mo maximum)."))
        return upload


class FirestopSystemForm(forms.ModelForm):
    """Système du catalogue ; les classements se cochent dans une liste fixe."""
    fire_ratings = forms.MultipleChoiceField(
        choices=[(rating, rating) for rating in FIRE_RATINGS], required=False,
        widget=forms.CheckboxSelectMultiple, label=_("Classements possibles"))

    class Meta:
        model = FirestopSystem
        fields = ['manufacturer', 'name', 'variant', 'category', 'eta_reference', 'fire_ratings', 'notes']
        widgets = {
            'manufacturer': forms.TextInput(attrs={'class': INPUT, 'list': 'manufacturers'}),
            'name': forms.TextInput(attrs={'class': INPUT}),
            'variant': forms.TextInput(attrs={'class': INPUT}),
            'category': forms.Select(attrs={'class': INPUT}),
            'eta_reference': forms.TextInput(attrs={'class': INPUT}),
            'notes': forms.Textarea(attrs={'class': INPUT, 'rows': 3}),
        }

    def clean_fire_ratings(self):
        # Ordre du plus faible au plus fort, quel que soit l'ordre des cases.
        chosen = set(self.cleaned_data['fire_ratings'])
        return [rating for rating in FIRE_RATINGS if rating in chosen]


class SystemDocumentForm(forms.ModelForm):
    """Nouvelle version d'un document de système (PDF ou image)."""
    class Meta:
        model = SystemDocument
        fields = ['kind', 'title', 'valid_from', 'file']
        widgets = {
            'kind': forms.Select(attrs={'class': INPUT}),
            'title': forms.TextInput(attrs={'class': INPUT}),
            'valid_from': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': INPUT}),
            'file': forms.ClearableFileInput(attrs={'class': 'w-full text-sm', 'accept': '.pdf,.png,.jpg,.jpeg'}),
        }

    def clean_file(self):
        upload = self.cleaned_data['file']
        extension = upload.name.rsplit('.', 1)[-1].lower() if '.' in upload.name else ''
        if extension not in ('pdf', 'png', 'jpg', 'jpeg'):
            raise forms.ValidationError(_("Type de fichier non accepté (%(types)s).") % {'types': 'pdf, png, jpg, jpeg'})
        if upload.size > MAX_DOCUMENT_SIZE:
            raise forms.ValidationError(_("Fichier trop volumineux (50 Mo maximum)."))
        return upload


class ZoneForm(forms.ModelForm):
    class Meta:
        model = Zone
        fields = ['level', 'room', 'description']
        widgets = {
            'level': forms.TextInput(attrs={'class': INPUT}),
            'room': forms.TextInput(attrs={'class': INPUT}),
            'description': forms.Textarea(attrs={'class': INPUT, 'rows': 2}),
        }


class PositionForm(forms.ModelForm):
    """Position : systèmes actifs (plus celui déjà choisi s'il a été archivé)."""
    class Meta:
        model = Position
        fields = ['quantity', 'system', 'fire_rating', 'nature', 'remark']
        widgets = {
            'quantity': forms.NumberInput(attrs={'class': INPUT, 'min': 1}),
            'system': forms.Select(attrs={'class': INPUT}),
            'fire_rating': forms.Select(attrs={'class': INPUT}),
            'nature': forms.Select(attrs={'class': INPUT}),
            'remark': forms.Textarea(attrs={'class': INPUT, 'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        systems = FirestopSystem.objects.filter(is_active=True)
        if self.instance.system_id:
            systems = systems | FirestopSystem.objects.filter(pk=self.instance.system_id)
        self.fields['system'].queryset = systems.distinct()


class StandardTextForm(forms.ModelForm):
    class Meta:
        model = StandardText
        fields = ['text']
        widgets = {'text': forms.Textarea(attrs={'class': INPUT, 'rows': 2})}
