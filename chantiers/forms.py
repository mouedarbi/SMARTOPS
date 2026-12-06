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
from .models import Chantier, ChantierDocument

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
