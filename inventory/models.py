"""
Fichier : models.py
Projet : SMARTOPS (Core Application)
Application : inventory
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Modèles d'équipement avec gestion dynamique des champs personnalisés.
"""

import re
import unicodedata

from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from .addresses import COUNTRY_CHOICES, format_address, navigation_url

# Formes juridiques retirées de la clé de comparaison des noms (« Janssen SA » = « janssen »).
LEGAL_FORMS = {
    'sa', 'nv', 'srl', 'bv', 'sprl', 'bvba', 'sc', 'cv', 'scrl', 'cvba', 'snc', 'vof', 'scs', 'commv',
    'asbl', 'vzw', 'acp', 'vme', 'sarl', 'sas', 'sasu', 'eurl', 'gmbh', 'ag', 'ltd', 'inc', 'llc', 'bv',
}


def normalize_name(name):
    """
    Clé de comparaison d'un nom de société : sans accents, majuscules, ponctuation ni forme juridique.
    « Résidence Les Tilleuls (ACP) » et « residence les tilleuls » donnent la même clé.
    """
    text = unicodedata.normalize('NFKD', name or '')
    text = ''.join(char for char in text if not unicodedata.combining(char)).lower()
    text = text.replace('&', ' et ').replace('.', '')   # s.a. → sa, s.p.r.l. → sprl
    words = re.sub(r'[^a-z0-9]+', ' ', text).split()
    kept = [word for word in words if word not in LEGAL_FORMS]
    return ' '.join(kept or words)


class ClientNumberSequence(models.Model):
    """Compteur des numéros clients (une seule ligne) : verrouillé à chaque numéro donné, jamais redonné."""
    last = models.PositiveIntegerField(default=0)

    @classmethod
    def next(cls):
        """À appeler dans une transaction."""
        sequence, _created = cls.objects.select_for_update().get_or_create(pk=1)
        sequence.last += 1
        sequence.save(update_fields=['last'])
        return sequence.last


class Client(models.Model):
    """
    Lead, prospect ou client : une seule fiche, qui change de statut sans jamais être copiée.
    Lead (contact sans besoin confirmé) → prospect (une visite est créée) → client (premier devis
    accepté, ou fiche créée directement comme client). Perdu / abandonné : sorties manuelles,
    réouvrables. Un client ne revient jamais en arrière.
    Le numéro client (CL-0001) n'est donné qu'au passage en client, par un compteur.
    """
    STATUS_CHOICES = (
        ('lead', _("Lead")),
        ('prospect', _("Prospect")),
        ('client', _("Client")),
        ('lost', _("Perdu")),
        ('abandoned', _("Abandonné")),
    )
    PIPELINE_STATUSES = ('lead', 'prospect', 'lost', 'abandoned')
    NUMBER_PREFIX = 'CL'

    name = models.CharField(max_length=255, verbose_name=_("Nom du Client"))
    # Nom normalisé (normalize_name), recalculé à chaque enregistrement : repère les doublons.
    name_key = models.CharField(max_length=255, blank=True, db_index=True, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='client', db_index=True,
                              verbose_name=_("Statut"))
    # Numéro client : vide tant que la fiche n'est pas client ; stocké en nombre (tri), affiché CL-0001.
    number = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False,
                                         verbose_name=_("Numéro client"))
    SOURCE_CHOICES = (
        ('phone', _("Appel téléphonique")),
        ('email', _("E-mail")),
        ('referral', _("Recommandation")),
        ('website', _("Site internet")),
        ('fire_report', _("Rapport des pompiers")),
        ('event', _("Salon / événement")),
        ('social', _("Réseaux sociaux")),
        ('other', _("Autre")),
    )
    source = models.CharField(max_length=100, choices=SOURCE_CHOICES, blank=True, verbose_name=_("Origine"))
    # Un lead n'a souvent qu'un nom et un téléphone : le reste est exigé pour un client créé directement.
    address = models.TextField(blank=True, verbose_name=_("Adresse"))
    contact_name = models.CharField(max_length=255, blank=True, verbose_name=_("Contact"))
    email = models.EmailField(blank=True, verbose_name=_("Email"))
    phone = models.CharField(max_length=50, verbose_name=_("Téléphone"), blank=True)
    vat_number = models.CharField(max_length=50, verbose_name=_("Numéro de TVA"), blank=True)
    is_active = models.BooleanField(default=True, verbose_name=_("Est Actif"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Date de création"))
    status_changed_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Statut modifié le"))

    class Meta:
        verbose_name = _("Client")
        verbose_name_plural = _("Clients")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        """Un client reçoit son numéro dès qu'il est client, par quelque chemin que ce soit (écran, API, module)."""
        self.name_key = normalize_name(self.name)
        if kwargs.get('update_fields') is not None and 'name' in kwargs['update_fields']:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'name_key'}
        if self.status == 'client' and self.number is None:
            with transaction.atomic():
                self.number = ClientNumberSequence.next()
                if kwargs.get('update_fields') is not None:
                    kwargs['update_fields'] = set(kwargs['update_fields']) | {'number'}
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    @property
    def reference(self):
        """CL-0001 : 4 chiffres minimum, grandit seul au-delà de 9999 ; vide sans numéro."""
        return f"{self.NUMBER_PREFIX}-{self.number:04d}" if self.number else ""

    @property
    def is_client(self):
        return self.status == 'client'

class Building(models.Model):
    """
    Représente un lieu (site / bâtiment) associé à un client.
    """
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='buildings', verbose_name=_("Client"))
    name = models.CharField(max_length=255, verbose_name=_("Nom du lieu"))
    # Adresse structurée (balises addr:* d'OpenStreetMap) : c'est la destination du technicien.
    street = models.CharField(max_length=255, blank=True, verbose_name=_("Rue"))
    house_number = models.CharField(max_length=20, blank=True, verbose_name=_("Numéro"))
    box = models.CharField(max_length=20, blank=True, verbose_name=_("Boîte"))
    postal_code = models.CharField(max_length=10, blank=True, verbose_name=_("Code postal"))
    city = models.CharField(max_length=100, blank=True, verbose_name=_("Ville"))
    country = models.CharField(max_length=2, choices=COUNTRY_CHOICES, default='BE', verbose_name=_("Pays"))
    # Archivé : plus proposé pour une nouvelle intervention, son historique reste consultable.
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))
    access_notes = models.TextField(blank=True, verbose_name=_("Accès / complément"),
                                    help_text=_("Étage, code de porte, entrée, consignes d'accès."))
    # Adresse complète sur une ligne, recomposée à chaque enregistrement à partir des champs
    # ci-dessus (recherche, API, affichage). Une ancienne adresse non découpée y reste telle quelle.
    address = models.TextField(verbose_name=_("Adresse du lieu"))

    class Meta:
        verbose_name = _("Lieu")
        verbose_name_plural = _("Lieux")

    def __str__(self):
        return f"{self.name} ({self.client.name})"

    def save(self, *args, **kwargs):
        """Recompose l'adresse complète dès que l'adresse structurée est renseignée."""
        if self.street:
            self.address = format_address(self.street, self.house_number, self.box,
                                          self.postal_code, self.city, self.country)
        super().save(*args, **kwargs)

    @property
    def is_address_complete(self):
        """Vrai si rue, numéro, code postal et ville sont renseignés (sinon : « Adresse à compléter »)."""
        return all((self.street, self.house_number, self.postal_code, self.city))

    @property
    def navigation_url(self):
        """Lien d'itinéraire vers le lieu (Google Maps), ou None sans adresse."""
        return navigation_url(self.address) if self.address else None

class EquipmentType(models.Model):
    """
    Définit une catégorie d'équipement (ex: HVAC, Ascenseur).
    """
    name = models.CharField(max_length=100, unique=True, verbose_name=_("Nom du type"))
    
    class Meta:
        verbose_name = _("Type d'équipement")
        verbose_name_plural = _("Types d'équipement")

    def __str__(self):
        return self.name

class EquipmentTypeField(models.Model):
    """
    Définit les champs additionnels requis pour un type d'équipement.
    """
    FIELD_TYPES = (
        ('text', _('Texte')),
        ('number', _('Nombre')),
        ('date', _('Date')),
    )
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.CASCADE, related_name='fields', verbose_name=_("Type"))
    field_name = models.CharField(max_length=100, verbose_name=_("Nom du champ"))
    field_type = models.CharField(max_length=20, choices=FIELD_TYPES, verbose_name=_("Type de champ"))
    required = models.BooleanField(default=False, verbose_name=_("Requis"))

    class Meta:
        verbose_name = _("Champ personnalisé")
        verbose_name_plural = _("Champs personnalisés")

    def __str__(self):
        return f"{self.field_name} ({self.equipment_type.name})"

from django.core.exceptions import ValidationError
from django.utils.dateparse import parse_date
import datetime

class Equipment(models.Model):
    """
    Entité principale d'équipement avec des attributs communs et dynamiques.
    """
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name='equipments', verbose_name=_("Lieu"))
    name = models.CharField(max_length=255, verbose_name=_("Nom de l'équipement"))
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, verbose_name=_("Type"))
    serial_number = models.CharField(max_length=100, unique=True, verbose_name=_("Numéro de série"))
    installed_at = models.DateField(verbose_name=_("Date d'installation"))
    
    # Stockage des valeurs des champs personnalisés
    custom_fields = models.JSONField(default=dict, blank=True, verbose_name=_("Champs personnalisés"))
    # Archivé : plus proposé pour une nouvelle intervention, son historique reste consultable.
    is_active = models.BooleanField(default=True, verbose_name=_("Actif"))

    def clean(self):
        """
        Valide la structure et les types des données dans custom_fields
        selon la définition des EquipmentTypeField associés.
        """
        super().clean()
        if not hasattr(self, 'equipment_type') or not self.equipment_type:
            return

        if self.custom_fields is None:
            self.custom_fields = {}
        elif not isinstance(self.custom_fields, dict):
            raise ValidationError({
                'custom_fields': _("Les champs personnalisés doivent être un objet JSON valide.")
            })

        expected_fields = self.equipment_type.fields.all()
        errors = {}

        for f in expected_fields:
            value = self.custom_fields.get(f.field_name)
            
            # 1. Vérification de l'obligation
            if f.required and (value is None or value == ""):
                errors[f.field_name] = _("Le champ personnalisé '%(name)s' est requis pour ce type d'équipement.") % {'name': f.field_name}
            elif value is not None and value != "":
                # 2. Validation des types
                if f.field_type == "number":
                    if not isinstance(value, (int, float)):
                        try:
                            float(value)
                        except (ValueError, TypeError):
                            errors[f.field_name] = _("Le champ '%(name)s' doit être numérique.") % {'name': f.field_name}
                elif f.field_type == "date":
                    if isinstance(value, (datetime.date, datetime.datetime)):
                        pass
                    elif isinstance(value, str):
                        parsed = parse_date(value)
                        if not parsed:
                            errors[f.field_name] = _("Le champ '%(name)s' doit être une date valide au format AAAA-MM-JJ.") % {'name': f.field_name}
                    else:
                        errors[f.field_name] = _("Le champ '%(name)s' doit être une date valide au format AAAA-MM-JJ.") % {'name': f.field_name}

        if errors:
            raise ValidationError(errors)

    class Meta:
        verbose_name = _("Équipement")
        verbose_name_plural = _("Équipements")

    def __str__(self):
        return f"{self.name} ({self.serial_number})"

