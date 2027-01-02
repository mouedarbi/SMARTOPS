"""
Fichier : serializers.py
Projet : SMARTOPS (Core Application)
Application : api
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Sérialiseurs DRF pour tous les modèles SMARTOPS.
"""

from plugins_system.hooks import call_hook, ticket_action_blockers
from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from drf_spectacular.utils import extend_schema_field
from accounts.models import CustomUser


class SmartOpsTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Jeton JWT enrichi du rôle de l'utilisateur."""
    @classmethod
    def get_token(cls, user):
        """Ajoute le rôle de l'utilisateur dans le jeton."""
        token = super().get_token(user)
        token['role'] = user.role
        return token

    def validate(self, attrs):
        """Connexion de l'application mobile : notée dans le journal d'activité (aucun signal de Django ici)."""
        from activity.models import ActivityEntry
        from activity.recorder import record_user_event
        data = super().validate(attrs)
        record_user_event(ActivityEntry.LOGIN, self.user, self.context.get('request'), actor=self.user)
        return data

from inventory.models import Client, Building, EquipmentType, EquipmentTypeField, Equipment
from maintenance.models import (ASSIGNABLE_TECHNICIANS, InterventionPhoto, MaintenanceTicket, Technician, ticket_type_allows_overlap,
                                ticket_types)
from maintenance.calendars import get_technician_calendar
from maintenance.services import (
    NOT_STARTED, equipment_characteristics, equipment_history, find_schedule_conflict, schedule_conflict_message,
)


class UserSerializer(serializers.ModelSerializer):
    """Identité et rôle de l'utilisateur."""
    class Meta:
        model = CustomUser
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'role']
        read_only_fields = ['id']


class MeSerializer(UserSerializer):
    """Utilisateur authentifié, avec le slug de son calendrier s'il est technicien."""
    calendar_slug = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ['calendar_slug']

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_calendar_slug(self, obj):
        technician = getattr(obj, 'technician_profile', None) if obj.is_field_worker else None
        return get_technician_calendar(technician).slug if technician else None


class ClientSerializer(serializers.ModelSerializer):
    """Client B2B, lead ou prospect (`status`) ; `reference` = numéro client CL-0001, vide avant le statut client."""
    reference = serializers.CharField(read_only=True)
    class Meta:
        model = Client
        fields = ['id', 'name', 'status', 'reference', 'address', 'contact_name', 'email', 'phone', 'vat_number',
                  'is_active', 'created_at']
        # Archivage par l'action archive / restore, qui vérifie les interventions ouvertes. Le statut
        # (lead → prospect → client) et le numéro client suivent le workflow commercial, pas l'API.
        read_only_fields = ['id', 'status', 'reference', 'is_active', 'created_at']


class BuildingSerializer(serializers.ModelSerializer):
    """
    Lieu d'un client, avec le nom du client. Adresse structurée (balises addr:* d'OpenStreetMap)
    et `address`, l'adresse complète sur une ligne (recomposée dès que `street` est renseignée ;
    conservée pour les anciennes versions de l'application mobile). `navigation_url` : lien
    d'itinéraire vers le lieu.
    """
    client_name = serializers.CharField(source='client.name', read_only=True)
    is_address_complete = serializers.BooleanField(read_only=True)
    navigation_url = serializers.CharField(read_only=True, allow_null=True)

    class Meta:
        model = Building
        fields = [
            'id', 'client', 'client_name', 'name', 'address',
            'street', 'house_number', 'box', 'postal_code', 'city', 'country', 'access_notes',
            'is_address_complete', 'navigation_url', 'is_active',
        ]
        read_only_fields = ['id', 'is_active']
        extra_kwargs = {'address': {'required': False}}


class EquipmentTypeFieldSerializer(serializers.ModelSerializer):
    """Champ personnalisé d'un type d'équipement."""
    class Meta:
        model = EquipmentTypeField
        fields = ['id', 'field_name', 'field_type', 'required']


class EquipmentTypeSerializer(serializers.ModelSerializer):
    """Type d'équipement avec ses champs personnalisés."""
    fields = EquipmentTypeFieldSerializer(many=True, read_only=True)

    class Meta:
        model = EquipmentType
        fields = ['id', 'name', 'fields']


class EquipmentSerializer(serializers.ModelSerializer):
    """Équipement, avec les noms de son lieu et de son type."""
    building_name = serializers.CharField(source='building.name', read_only=True)
    equipment_type_name = serializers.CharField(source='equipment_type.name', read_only=True)
    client_name = serializers.CharField(source='building.client.name', read_only=True)

    class Meta:
        model = Equipment
        fields = [
            'id', 'building', 'building_name', 'client_name',
            'name', 'equipment_type', 'equipment_type_name',
            'serial_number', 'installed_at', 'custom_fields', 'is_active',
        ]
        read_only_fields = ['id', 'is_active']


class TechnicianSerializer(serializers.ModelSerializer):
    """Technicien avec son compte utilisateur."""
    user = UserSerializer(read_only=True)
    calendar_slug = serializers.SerializerMethodField()

    class Meta:
        model = Technician
        fields = ['id', 'user', 'specialties', 'is_active', 'calendar_slug']

    def get_calendar_slug(self, obj) -> str:
        return get_technician_calendar(obj).slug


class InterventionPhotoSerializer(serializers.ModelSerializer):
    """Photo d'intervention (avant, pendant, après), avec son auteur."""
    phase_display = serializers.CharField(source='get_phase_display', read_only=True)
    uploaded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = InterventionPhoto
        fields = ['id', 'ticket', 'image', 'caption', 'phase', 'phase_display',
                  'uploaded_by', 'uploaded_by_name', 'uploaded_at']
        read_only_fields = ['id', 'ticket', 'uploaded_by', 'uploaded_at']

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_uploaded_by_name(self, obj):
        """Nom complet de l'auteur de la photo, ou son identifiant."""
        if obj.uploaded_by:
            return obj.uploaded_by.get_full_name() or obj.uploaded_by.username
        return None


class EquipmentCharacteristicSerializer(serializers.Serializer):
    """Caractéristique renseignée d'un appareil (champ personnalisé de son type)."""
    label = serializers.CharField()
    type = serializers.CharField(help_text="Type du champ : text, number ou date.")
    value = serializers.JSONField(help_text="Valeur brute : texte, nombre, ou date AAAA-MM-JJ.")


class EquipmentBuildingSerializer(serializers.ModelSerializer):
    """Lieu de l'appareil, avec son client, son adresse et ses consignes d'accès."""
    client_name = serializers.CharField(source='client.name', read_only=True)
    is_address_complete = serializers.BooleanField(read_only=True)
    navigation_url = serializers.CharField(read_only=True, allow_null=True)

    class Meta:
        model = Building
        fields = [
            'name', 'client_name',
            'street', 'house_number', 'box', 'postal_code', 'city',
            'address', 'is_address_complete', 'access_notes', 'navigation_url',
        ]


class EquipmentHistorySerializer(serializers.ModelSerializer):
    """
    Intervention passée sur l'appareil. `date` : fin réelle, sinon fin prévue.
    Pas de nom de technicien : l'historique dit ce qui a été fait, pas qui l'a fait.
    """
    # Codes en texte simple : un second enum « status » renommerait ceux du schéma existant.
    type = serializers.CharField(read_only=True)
    type_display = serializers.CharField(source='get_type_display', read_only=True)
    status = serializers.CharField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    date = serializers.DateTimeField(source='history_date', read_only=True)
    report = serializers.CharField(source='intervention_report', read_only=True)

    class Meta:
        model = MaintenanceTicket
        fields = ['id', 'type', 'type_display', 'status', 'status_display', 'date', 'report']


class EquipmentDetailSerializer(serializers.ModelSerializer):
    """
    Fiche de l'appareil transmise avec le ticket au technicien : type, caractéristiques,
    lieu et, sur le détail d'un ticket seulement, l'historique (null dans les listes).
    """
    type_name = serializers.CharField(source='equipment_type.name', read_only=True)
    characteristics = serializers.SerializerMethodField()
    building = EquipmentBuildingSerializer(read_only=True)
    history = serializers.SerializerMethodField()

    class Meta:
        model = Equipment
        fields = ['name', 'serial_number', 'type_name', 'installed_at', 'characteristics', 'building', 'history']

    @extend_schema_field(EquipmentCharacteristicSerializer(many=True))
    def get_characteristics(self, obj):
        """Caractéristiques renseignées, dans l'ordre des champs du type."""
        return equipment_characteristics(obj)

    @extend_schema_field(EquipmentHistorySerializer(many=True, allow_null=True))
    def get_history(self, obj):
        """Historique calculé par MaintenanceTicketSerializer (`history` du contexte), sinon null."""
        history = self.context.get('history')
        return None if history is None else EquipmentHistorySerializer(history, many=True).data


class TicketTypeSerializer(serializers.Serializer):
    """Type d'intervention (Paramètres) : libellé dans la langue de l'utilisateur, couleur des plannings."""
    code = serializers.CharField()
    label = serializers.CharField()
    color = serializers.CharField()
    selectable = serializers.BooleanField(help_text="Proposé à la création d'une intervention.")
    allows_overlap = serializers.BooleanField(help_text="Peut chevaucher le planning d'un technicien.")
    module = serializers.CharField(help_text="Module qui a créé le type (vide : Core).")
    is_active = serializers.BooleanField()


class MaintenanceTicketSerializer(serializers.ModelSerializer):
    """Ticket de maintenance avec ses libellés et ses photos."""
    equipment_name = serializers.CharField(source='equipment.name', read_only=True)
    technician_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    type_display = serializers.CharField(source='get_type_display', read_only=True)
    photos = InterventionPhotoSerializer(many=True, read_only=True)
    equipment_detail = serializers.SerializerMethodField()
    building_name = serializers.CharField(source='building.name', read_only=True)
    building_detail = serializers.SerializerMethodField()
    modules = serializers.SerializerMethodField()

    class Meta:
        model = MaintenanceTicket
        fields = [
            'id', 'building', 'building_name', 'building_detail',
            'equipment', 'equipment_name', 'equipment_detail',
            'kind', 'technician', 'technician_name',
            'type', 'type_display',
            'planned_start', 'planned_end',
            'effective_start', 'effective_end',
            'start_latitude', 'start_longitude',
            'status', 'status_display',
            'description', 'intervention_report',
            'photos', 'modules',
            'created_at', 'updated_at',
        ]
        # Le statut est fixé par le système (assignation) ou par le technicien (start / stop).
        # `kind` : « team » pour une intervention d'équipe, créée depuis l'interface web.
        read_only_fields = ['id', 'kind', 'status', 'effective_start', 'effective_end', 'created_at', 'updated_at']
        # Lieu facultatif dans la requête : sans lui, le ticket prend celui de son équipement.
        extra_kwargs = {'building': {'required': False}}

    def validate_type(self, value):
        """Type d'intervention actif de la table des types (celui du ticket reste permis)."""
        ticket_type = ticket_types().get(value)
        if ticket_type is None or (not ticket_type.is_active and value != getattr(self.instance, 'type', None)):
            raise serializers.ValidationError(_("Type d'intervention inconnu ou désactivé."))
        return value

    def validate(self, attrs):
        """
        Refuse un technicien à la création (on l'assigne par une modification),
        refuse un appareil archivé et un technicien inactif, vérifie que la fin prévue suit le début prévu
        et refuse un conflit de planning avec une autre intervention du même technicien.
        """
        attrs = super().validate(attrs)
        instance = self.instance
        if instance is None and attrs.get('technician'):
            raise serializers.ValidationError({'technician': "Un ticket est créé sans technicien ; assignez-le ensuite en le modifiant."})

        def current(field):
            return attrs[field] if field in attrs else getattr(instance, field, None)

        # Lieu obligatoire : envoyé, sinon celui de l'équipement ; l'équipement doit être de ce lieu.
        building, equipment = current('building'), current('equipment')
        if building is None and equipment is None:
            raise serializers.ValidationError({'building': _("Indiquez le lieu de l'intervention.")})
        if building is not None and equipment is not None and equipment.building_id != building.pk:
            raise serializers.ValidationError({'equipment': _("Cet équipement n'appartient pas au lieu choisi.")})

        # Un appareil archivé ne reçoit plus de nouvelle intervention.
        equipment = attrs.get('equipment')
        if equipment and not equipment.is_active and equipment.pk != getattr(instance, 'equipment_id', None):
            raise serializers.ValidationError({'equipment': _("Cet appareil est archivé.")})

        # Seul un technicien assignable (profil actif d'un intervenant terrain en service) reçoit une nouvelle
        # intervention.
        technician = attrs.get('technician')
        if (technician and technician.pk != getattr(instance, 'technician_id', None)
                and not Technician.objects.filter(ASSIGNABLE_TECHNICIANS, pk=technician.pk).exists()):
            raise serializers.ValidationError({'technician': _("Ce technicien n'est plus actif.")})
        if technician and instance is not None and technician.pk != instance.technician_id:
            blockers = ticket_action_blockers(
                instance, 'assign', technicians=[technician],
                planned_start=current('planned_start'), planned_end=current('planned_end'))
            if blockers:
                raise serializers.ValidationError({'technician': blockers})

        start, end = current('planned_start'), current('planned_end')
        if start and end and end <= start:
            raise serializers.ValidationError({'planned_end': "La date de fin prévue doit être postérieure à la date de début prévue."})

        # Conflit de planning : seulement pour une intervention pas encore démarrée, avec un technicien.
        status = instance.status if instance else 'pending'
        if status in NOT_STARTED:
            conflict = find_schedule_conflict(current('technician'), start, end, exclude_pk=getattr(instance, 'pk', None))
            # Une urgence peut chevaucher le planning du technicien.
            if conflict and not ticket_type_allows_overlap(current('type')):
                raise serializers.ValidationError({'planned_start': f"Conflit de planning : {schedule_conflict_message(conflict)}"})
        return attrs

    @extend_schema_field(EquipmentDetailSerializer(allow_null=True))
    def get_equipment_detail(self, obj):
        """
        Fiche de l'appareil. L'historique n'est calculé que sur le détail d'un ticket
        (action `retrieve`) : dans les listes, une requête par ticket serait de trop.
        """
        if not obj.equipment_id:
            return None
        view = self.context.get('view')
        history = equipment_history(obj) if getattr(view, 'action', None) == 'retrieve' else None
        return EquipmentDetailSerializer(obj.equipment, context={'history': history}).data

    @extend_schema_field(serializers.DictField())
    def get_modules(self, obj):
        """Données des modules premium actifs, par nom de module (vide sans module)."""
        return dict(call_hook('extend_ticket_api', ticket=obj, request=self.context.get('request')))

    @extend_schema_field(EquipmentBuildingSerializer)
    def get_building_detail(self, obj):
        """Lieu de l'intervention (adresse, accès, itinéraire), avec ou sans équipement."""
        return EquipmentBuildingSerializer(obj.building).data

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_technician_name(self, obj):
        """Nom du technicien affecté, ou None."""
        if obj.technician:
            return str(obj.technician)
        return None


# Heure du geste envoyée par l'application mobile (mode hors-ligne) : elle vient
# de l'horloge du téléphone, on l'accepte dans des bornes réalistes.
FIELD_TIME_CLOCK_SKEW = timedelta(minutes=5)
FIELD_TIME_MAX_DELAY = timedelta(days=7)


def validate_field_time(value):
    """
    Vérifie une heure terrain : pas plus de 5 min dans le futur (décalage
    d'horloge toléré), pas plus de 7 jours dans le passé (planning mobile).
    """
    if value is None:
        return value
    now = timezone.now()
    if value > now + FIELD_TIME_CLOCK_SKEW:
        raise serializers.ValidationError(_("L'heure envoyée est dans le futur."))
    if value < now - FIELD_TIME_MAX_DELAY:
        raise serializers.ValidationError(_("L'heure envoyée date de plus de 7 jours."))
    return value


class TicketStartSerializer(serializers.Serializer):
    """
    Démarrage d'une intervention : position GPS facultative et heure réelle
    du démarrage (facultative, envoyée par l'application hors-ligne).
    """
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    started_at = serializers.DateTimeField(
        required=False, allow_null=True,
        help_text="Heure réelle du démarrage (ISO 8601 avec fuseau). Absente : heure de réception.",
    )

    def validate_started_at(self, value):
        """Bornes de l'heure terrain."""
        return validate_field_time(value)


class TicketStopSerializer(serializers.Serializer):
    """
    Clôture d'une intervention : rapport, statut final (terminée ou à replanifier)
    et heure réelle de la clôture (facultative, envoyée par l'application hors-ligne).
    Le ticket est passé dans le contexte (`ticket`) pour comparer avec son début effectif.
    """
    intervention_report = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(
        choices=['done', 'to_reschedule'],
        default='done',
    )
    ended_at = serializers.DateTimeField(
        required=False, allow_null=True,
        help_text="Heure réelle de la clôture (ISO 8601 avec fuseau). Absente : heure de réception.",
    )

    def validate_ended_at(self, value):
        """Bornes de l'heure terrain, et fin strictement après le début effectif."""
        value = validate_field_time(value)
        ticket = self.context.get('ticket')
        if value is not None and ticket is not None and ticket.effective_start and value <= ticket.effective_start:
            raise serializers.ValidationError(
                _("L'heure de fin doit être postérieure à l'heure de début de l'intervention.")
            )
        return value
