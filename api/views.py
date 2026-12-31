"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : api
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : ViewSets DRF pour l'API REST SMARTOPS v1.1.0, sous permissions Django (api/permissions.py).
"""

import hmac
import logging

from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.views import APIView
from django.db.models import Q, ProtectedError

from plugins_system.hooks import deletion_blockers, ticket_action_blockers
from django.utils.translation import gettext as _, gettext_noop
from django.utils import timezone
from datetime import timedelta
from drf_spectacular.utils import extend_schema, inline_serializer, OpenApiParameter
from rest_framework import serializers
from rest_framework_simplejwt.views import TokenObtainPairView

from accounts import permissions as perms
from accounts.models import CustomUser
from accounts.permissions import has_permissions, has_technician_portal
from accounts.security import get_client_ip
from licensing.models import Plugin
from inventory.models import Client, Building, EquipmentType, Equipment
from inventory.services import ArchiveError, archive, restore
from maintenance.models import ASSIGNABLE_TECHNICIANS, Technician, MaintenanceTicket, InterventionPhoto
from maintenance.services import related_ticket_ids, reschedule_ticket, technician_tickets, with_display_start
from maintenance.team import assigned_to

# Les sessions d'équipe (démarrer, pause, arrêter) passent encore par l'application web technicien.
TEAM_TICKET_WEB_ONLY = "Intervention d'équipe : démarrez et arrêtez votre session depuis l'application web technicien."

from .serializers import (
    TicketTypeSerializer,
    MeSerializer,
    UserSerializer,
    ClientSerializer,
    BuildingSerializer,
    EquipmentTypeSerializer,
    EquipmentSerializer,
    TechnicianSerializer,
    MaintenanceTicketSerializer,
    TicketStartSerializer,
    TicketStopSerializer,
    InterventionPhotoSerializer,
)
from .permissions import (
    TICKET_ACTION_PERMISSIONS, ActivePermissions, FieldActionPermission, LoginOnly, declared,
    model_action_permissions,
)
from .throttles import MobileLicenseRateThrottle, TokenObtainRateThrottle


class ThrottledTokenObtainPairView(TokenObtainPairView):
    """Obtention du jeton JWT, limitée par adresse IP."""
    throttle_classes = [TokenObtainRateThrottle]


@extend_schema(tags=['Auth'])
class MeView(APIView):
    """Retourne les informations de l'utilisateur authentifié."""
    permission_classes = [LoginOnly]
    required_permissions = ()

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        """Renvoie l'utilisateur authentifié."""
        serializer = MeSerializer(request.user)
        return Response(serializer.data)


class ProtectedDestroyMixin:
    """
    Suppression refusée en 409 (`protected_detail`) tant que des éléments dépendants existent
    (clés étrangères PROTECT : lieux d'un client, appareils d'un lieu, tickets d'un appareil…).
    """
    protected_detail = ""

    def destroy(self, request, *args, **kwargs):
        """Supprime l'élément, ou renvoie 409 s'il a encore des éléments dépendants."""
        blockers = deletion_blockers(self.get_object(), 'delete')
        if blockers:
            return Response({'detail': " ".join(blockers)}, status=status.HTTP_409_CONFLICT)
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'detail': _(self.protected_detail)}, status=status.HTTP_409_CONFLICT)


class ArchiveActionsMixin:
    """
    Actions `archive` et `restore` (POST) d'un client, d'un lieu ou d'un appareil, et filtre
    ?is_active=true|false des listes. Archivage refusé en 409 tant qu'une intervention y est
    en attente, planifiée ou en cours ; réactivation refusée en 409 si le parent est archivé.
    """

    def filter_queryset(self, queryset):
        """Applique ?is_active=true|false en plus des filtres de la vue."""
        queryset = super().filter_queryset(queryset)
        is_active = self.request.query_params.get('is_active')
        if is_active in ('true', 'false'):
            queryset = queryset.filter(is_active=is_active == 'true')
        return queryset

    def _toggle(self, function):
        obj = self.get_object()
        try:
            function(obj)
        except ArchiveError as error:
            return Response({'detail': str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(self.get_serializer(obj).data)

    @extend_schema(request=None, summary="Archiver (avec les lieux et appareils qu'il contient)")
    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        """Archive l'élément et ce qu'il contient ; 409 s'il a des interventions ouvertes."""
        return self._toggle(archive)

    @extend_schema(request=None, summary="Réactiver (seul, parent d'abord)")
    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        """Réactive l'élément seul ; 409 si son client ou son lieu est archivé."""
        return self._toggle(restore)


@extend_schema(tags=['Inventaire'], parameters=[OpenApiParameter('is_active', bool, description="Filtrer actifs / archivés")])
class ClientViewSet(ArchiveActionsMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """CRUD complet sur les clients B2B."""
    protected_detail = gettext_noop("Ce client a encore des lieux : supprimez-les d'abord.")
    serializer_class = ClientSerializer
    permission_classes = [ActivePermissions]
    action_permissions = model_action_permissions(perms.CLIENT_VIEW, perms.CLIENT_ADD, perms.CLIENT_CHANGE,
                                                  perms.CLIENT_DELETE, archive=True)
    required_permissions = declared(action_permissions)

    def get_queryset(self):
        """Fiches par nom, filtrables par statut (?status=client, lead, prospect, lost, abandoned)."""
        qs = Client.objects.all().order_by('name')
        status = self.request.query_params.get('status')
        if status:
            qs = qs.filter(status=status)
        return qs


@extend_schema(tags=['Inventaire'], parameters=[OpenApiParameter('is_active', bool, description="Filtrer actifs / archivés")])
class BuildingViewSet(ArchiveActionsMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """CRUD complet sur les lieux."""
    protected_detail = gettext_noop("Ce lieu a encore des appareils : supprimez-les d'abord.")
    serializer_class = BuildingSerializer
    permission_classes = [ActivePermissions]
    action_permissions = model_action_permissions(perms.BUILDING_VIEW, perms.BUILDING_ADD, perms.BUILDING_CHANGE,
                                                  perms.BUILDING_DELETE, archive=True)
    required_permissions = declared(action_permissions)

    def get_queryset(self):
        """Lieux par nom, filtrables par client (?client=)."""
        qs = Building.objects.select_related('client').order_by('name')
        client_id = self.request.query_params.get('client')
        if client_id:
            qs = qs.filter(client_id=client_id)
        return qs


@extend_schema(tags=['Maintenance'], responses=TicketTypeSerializer(many=True))
class TicketTypeListView(APIView):
    """Types d'intervention actifs (libellés dans la langue de l'utilisateur, couleurs des plannings).
    Ouverte à tout connecté (décision D12 revue, option A) : l'application mobile en a besoin."""
    permission_classes = [LoginOnly]
    required_permissions = ()

    def get(self, request):
        from maintenance.interne import types_intervention
        return Response(TicketTypeSerializer(types_intervention(), many=True).data)


@extend_schema(tags=['Inventaire'])
class EquipmentTypeViewSet(ProtectedDestroyMixin, viewsets.ModelViewSet):
    """CRUD sur les types d'équipements."""
    protected_detail = gettext_noop("Ce type est encore utilisé par des appareils.")
    queryset = EquipmentType.objects.prefetch_related('fields').order_by('name')
    serializer_class = EquipmentTypeSerializer
    permission_classes = [ActivePermissions]
    action_permissions = model_action_permissions(perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD,
                                                  perms.EQUIPMENT_TYPE_CHANGE, perms.EQUIPMENT_TYPE_DELETE)
    required_permissions = declared(action_permissions)


@extend_schema(tags=['Inventaire'], parameters=[OpenApiParameter('is_active', bool, description="Filtrer actifs / archivés")])
class EquipmentViewSet(ArchiveActionsMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """CRUD complet sur les équipements."""
    protected_detail = gettext_noop("Cet appareil a des interventions : il ne peut pas être supprimé tant qu'elles existent.")
    serializer_class = EquipmentSerializer
    permission_classes = [ActivePermissions]
    action_permissions = model_action_permissions(perms.EQUIPMENT_VIEW, perms.EQUIPMENT_ADD, perms.EQUIPMENT_CHANGE,
                                                  perms.EQUIPMENT_DELETE, archive=True)
    required_permissions = declared(action_permissions)

    def get_queryset(self):
        """Équipements par nom, filtrables par lieu (?building=)."""
        qs = Equipment.objects.select_related(
            'building', 'building__client', 'equipment_type'
        ).order_by('name')
        building_id = self.request.query_params.get('building')
        if building_id:
            qs = qs.filter(building_id=building_id)
        return qs


@extend_schema(tags=['Maintenance'])
class TechnicianViewSet(viewsets.ReadOnlyModelViewSet):
    """Liste des techniciens (lecture seule via API)."""
    queryset = Technician.objects.select_related('user').filter(ASSIGNABLE_TECHNICIANS)
    serializer_class = TechnicianSerializer
    permission_classes = [ActivePermissions]
    action_permissions = {action: (perms.TECHNICIAN_VIEW,) for action in ('list', 'retrieve', 'metadata')}
    required_permissions = declared(action_permissions)


# Écart au-delà duquel une heure terrain est tracée comme synchronisée en différé.
DEFERRED_SYNC_THRESHOLD = timedelta(minutes=2)


def log_deferred_action(ticket, action, field_time, received_at):
    """
    Trace, dans le logger `api.mobile`, une action dont l'heure terrain précède
    la réception de plus de 2 min (synchronisation après un passage hors-ligne).
    Aucune donnée personnelle : n° du ticket, action et heures seulement.
    """
    if field_time and received_at - field_time > DEFERRED_SYNC_THRESHOLD:
        mobile_logger.info(
            "Action synchronisée en différé : ticket #%s, %s, heure terrain %s, reçue %s.",
            ticket.id, action,
            timezone.localtime(field_time).isoformat(timespec='seconds'),
            timezone.localtime(received_at).isoformat(timespec='seconds'),
        )


def validate_or_detail(serializer, time_field):
    """
    Valide le serializer ; une heure terrain refusée (`started_at` / `ended_at`)
    est renvoyée en `{"detail": "…"}` comme les autres refus de start/stop.
    Retourne la réponse 400 à renvoyer, ou None si les données sont valides.
    """
    if serializer.is_valid():
        return None
    if time_field in serializer.errors:
        return Response({'detail': serializer.errors[time_field][0]}, status=status.HTTP_400_BAD_REQUEST)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


TICKET_NOT_DELETABLE = gettext_noop(
    "Une intervention démarrée ou clôturée ne peut pas être supprimée : elle reste dans l'historique."
)

# Relations lues par `equipment_detail` (fiche de l'appareil) dans MaintenanceTicketSerializer.
EQUIPMENT_DETAIL_RELATED = ('equipment__equipment_type', 'equipment__building__client', 'building__client')
EQUIPMENT_DETAIL_PREFETCH = ('equipment__equipment_type__fields',)


@extend_schema(tags=['Maintenance'])
class MaintenanceTicketViewSet(viewsets.ModelViewSet):
    """
    CRUD sur les tickets de maintenance (D3) : maintenance.view_maintenanceticket = tous les tickets ; sans elle,
    l'intervenant terrain (règle de l'interface terrain) ne voit que les siens, et lit en plus (détail et photos)
    les tickets liés aux leurs. Actions terrain : l'intervenant du ticket, ou qui a le droit de l'action.
    """
    serializer_class = MaintenanceTicketSerializer
    permission_classes = [ActivePermissions, FieldActionPermission]
    action_permissions = TICKET_ACTION_PERMISSIONS
    field_action_permissions = {'start': perms.TICKET_CHANGE, 'stop': perms.TICKET_CHANGE, 'photos': perms.PHOTO_ADD}
    required_permissions = declared(action_permissions)

    def get_queryset(self):
        """
        Tickets du plus récent au plus ancien : tous avec maintenance.view_maintenanceticket ; sinon ceux de
        l'intervenant terrain, qui ouvre aussi en lecture (détail, photos en GET) les tickets liés aux siens, même
        assignés à un collègue : intervention d'origine d'un ticket de suite, ou suite d'une intervention qu'il a
        clôturée ; sinon aucun. Filtres : ?status= et, avec maintenance.view_technician, ?technician=.
        """
        qs = MaintenanceTicket.objects.select_related(
            'equipment', 'technician', 'technician__user', *EQUIPMENT_DETAIL_RELATED
        ).prefetch_related(*EQUIPMENT_DETAIL_PREFETCH).order_by('-created_at')

        user = self.request.user
        if not has_permissions(user, (perms.TICKET_VIEW,)):
            tech = getattr(user, 'technician_profile', None) if has_technician_portal(user) else None
            if tech is None:
                return MaintenanceTicket.objects.none()
            if self.is_linked_read():
                qs = qs.filter(assigned_to(tech) | Q(pk__in=related_ticket_ids(tech)))
            else:
                qs = qs.filter(assigned_to(tech))

        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)

        technician_id = self.request.query_params.get('technician')
        if technician_id and technician_id.isdigit() and has_permissions(user, (perms.TECHNICIAN_VIEW,)):
            qs = qs.filter(assigned_to(int(technician_id)))

        return qs

    def is_linked_read(self):
        """Lecture ouverte aux tickets liés : détail d'un ticket ou liste de ses photos."""
        return self.action == 'retrieve' or (self.action == 'photos' and self.request.method == 'GET')

    def perform_update(self, serializer):
        """Changer le technicien d'un ticket exige maintenance.assign_ticket, comme à l'écran."""
        if ('technician' in serializer.validated_data
                and serializer.validated_data['technician'] != serializer.instance.technician
                and not has_permissions(self.request.user, (perms.TICKET_ASSIGN,))):
            raise PermissionDenied
        serializer.save()

    @extend_schema(responses={204: None, 409: inline_serializer('TicketNotDeletable', {'detail': serializers.CharField()})})
    def destroy(self, request, *args, **kwargs):
        """Supprime une intervention non démarrée ou annulée ; en cours ou clôturée : 409."""
        ticket = self.get_object()
        if not ticket.is_deletable:
            return Response({'detail': _(TICKET_NOT_DELETABLE)}, status=status.HTTP_409_CONFLICT)
        blockers = deletion_blockers(ticket, 'delete')
        if blockers:
            return Response({'detail': " ".join(blockers)}, status=status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)

    @extend_schema(
        request=TicketStartSerializer,
        responses=MaintenanceTicketSerializer,
        summary="Démarrer une intervention",
        description=(
            "`started_at` (facultatif) : heure réelle du démarrage, envoyée par l'application "
            "en différé après un démarrage hors-ligne. Absent ou null : heure de réception."
        ),
    )
    @action(detail=True, methods=['post'], url_path='start')
    def start(self, request, pk=None):
        """
        Passe le ticket en `in_progress` et enregistre l'heure de début :
        celle envoyée par l'application (`started_at`), sinon l'heure de réception.
        """
        received_at = timezone.now()
        ticket = self.get_object()

        if ticket.is_team:
            return Response({'detail': TEAM_TICKET_WEB_ONLY}, status=status.HTTP_409_CONFLICT)

        if ticket.status not in ('pending', 'planned'):
            return Response(
                {'detail': f"Impossible de démarrer un ticket au statut '{ticket.get_status_display()}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = TicketStartSerializer(data=request.data)
        error = validate_or_detail(serializer, 'started_at')
        if error:
            return error
        blockers = ticket_action_blockers(ticket, 'start', request.user)
        if blockers:
            return Response({'detail': " ".join(blockers)}, status=status.HTTP_409_CONFLICT)

        ticket.status = 'in_progress'
        started_at = serializer.validated_data.get('started_at')
        ticket.effective_start = started_at or received_at
        if serializer.validated_data.get('latitude'):
            ticket.start_latitude = serializer.validated_data['latitude']
            ticket.start_longitude = serializer.validated_data['longitude']
        ticket.save()
        log_deferred_action(ticket, 'start', started_at, received_at)

        return Response(MaintenanceTicketSerializer(ticket).data)

    @extend_schema(
        request=TicketStopSerializer,
        responses=MaintenanceTicketSerializer,
        summary="Terminer une intervention",
        description=(
            "`ended_at` (facultatif) : heure réelle de la clôture, envoyée par l'application "
            "en différé après une clôture hors-ligne. Absent ou null : heure de réception. "
            "Elle doit être postérieure au début effectif du ticket."
        ),
    )
    @action(detail=True, methods=['post'], url_path='stop')
    def stop(self, request, pk=None):
        """
        Passe le ticket en `done` ou `to_reschedule` et enregistre l'heure de fin :
        celle envoyée par l'application (`ended_at`), sinon l'heure de réception.
        En `to_reschedule`, un ticket de suite est créé en attente, sans technicien.
        """
        received_at = timezone.now()
        ticket = self.get_object()

        if ticket.is_team:
            return Response({'detail': TEAM_TICKET_WEB_ONLY}, status=status.HTTP_409_CONFLICT)

        if ticket.status != 'in_progress':
            return Response(
                {'detail': "Seul un ticket 'En cours' peut être terminé."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = TicketStopSerializer(data=request.data, context={'ticket': ticket})
        error = validate_or_detail(serializer, 'ended_at')
        if error:
            return error

        report = serializer.validated_data.get('intervention_report') or None
        ended_at = serializer.validated_data.get('ended_at')
        final_status = serializer.validated_data.get('status') or 'done'
        blockers = ticket_action_blockers(ticket, 'close', request.user, final_status=final_status)
        if blockers:
            return Response({'detail': " ".join(blockers)}, status=status.HTTP_409_CONFLICT)
        if serializer.validated_data.get('status') == 'to_reschedule':
            reschedule_ticket(ticket, report, ended_at=ended_at)
        else:
            ticket.status = 'done'
            ticket.effective_end = ended_at or received_at
            if report:
                ticket.intervention_report = report
            ticket.save()
        log_deferred_action(ticket, f"stop ({ticket.status})", ended_at, received_at)

        return Response(MaintenanceTicketSerializer(ticket).data)

    @extend_schema(
        request=InterventionPhotoSerializer,
        responses=InterventionPhotoSerializer(many=True),
        summary="Lister ou ajouter des photos d'intervention",
    )
    @action(detail=True, methods=['get', 'post'], url_path='photos',
            parser_classes=[MultiPartParser, FormParser])
    def photos(self, request, pk=None):
        """GET : photos du ticket. POST (multipart) : ajoute une photo."""
        ticket = self.get_object()

        if request.method == 'GET':
            qs = ticket.photos.select_related('uploaded_by').all()
            return Response(InterventionPhotoSerializer(qs, many=True).data)

        serializer = InterventionPhotoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(ticket=ticket, uploaded_by=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Technicien Mobile'])
class MyInterventionsView(APIView):
    """
    Endpoint dédié à l'app mobile technicien (règle de l'interface terrain : maintenance.access_technician_portal
    et statut d'intervenant terrain). Retourne les interventions du jour ou de la semaine.
    """
    permission_classes = [LoginOnly]
    required_permissions = (perms.TECHNICIAN_PORTAL_ACCESS,)
    requires_field_worker = True

    @extend_schema(
        responses=MaintenanceTicketSerializer(many=True),
        parameters=[
            OpenApiParameter('range', description="'today' ou 'week'", default='today'),
        ],
    )
    def get(self, request):
        """
        Interventions du technicien connecté, datées par leur début effectif
        s'il existe : aujourd'hui (par défaut) ou la semaine (?range=week).
        """
        if not has_technician_portal(request.user):
            return Response({'detail': 'Réservé aux techniciens.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            tech = request.user.technician_profile
        except Exception:
            return Response({'detail': 'Profil technicien introuvable.'}, status=status.HTTP_404_NOT_FOUND)

        now = timezone.now()
        # Bornes du jour dans le fuseau local (TIME_ZONE), pas en UTC
        today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)
        week_end = today_start + timedelta(days=7)

        # Datation : début effectif si démarrée, sinon début prévu
        range_end = week_end if request.query_params.get('range', 'today') == 'week' else today_end
        tickets = with_display_start(technician_tickets(tech)).select_related(
            'technician__user', *EQUIPMENT_DETAIL_RELATED
        ).prefetch_related('photos', *EQUIPMENT_DETAIL_PREFETCH).filter(
            display_start__gte=today_start,
            display_start__lt=range_end,
        ).order_by('display_start')

        serializer = MaintenanceTicketSerializer(tickets, many=True)
        return Response(serializer.data)


MOBILE_MODULE_SLUG = 'smartops-mobile'
mobile_logger = logging.getLogger('api.mobile')


@extend_schema(
    tags=['Technicien mobile'], auth=[],
    request=inline_serializer('MobileLicenseVerifyRequest', {'license_key': serializers.CharField()}),
    responses={
        200: inline_serializer('MobileLicenseValid', {
            'valid': serializers.BooleanField(), 'module': serializers.CharField(), 'version': serializers.CharField(),
        }),
        403: inline_serializer('MobileLicenseInvalid', {'valid': serializers.BooleanField(), 'detail': serializers.CharField()}),
    },
)
class MobileLicenseVerifyView(APIView):
    """
    Vérifie la clé de licence saisie dans l'application mobile à sa configuration.
    Contrôle local (module SmartOps Mobile installé et actif sur ce Core), sans appel au Portail.
    Même réponse 403 pour une clé fausse et un module absent ; la clé n'est jamais journalisée.
    """
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [MobileLicenseRateThrottle]

    def post(self, request):
        """
        Vérifie la clé saisie dans l'application : 200 si elle est celle du module
        SmartOps Mobile actif, sinon 403.
        """
        key = request.data.get('license_key') if hasattr(request.data, 'get') else None
        key = key.strip() if isinstance(key, str) else ''
        plugin = Plugin.objects.filter(slug=MOBILE_MODULE_SLUG, is_active=True).first()
        ip = get_client_ip(request)

        if key and plugin and plugin.license_key and hmac.compare_digest(
            key.encode(), plugin.license_key.strip().encode()
        ):
            mobile_logger.info("Licence mobile valide (IP %s).", ip)
            return Response({'valid': True, 'module': MOBILE_MODULE_SLUG, 'version': plugin.version})

        mobile_logger.warning("Licence mobile refusée (IP %s).", ip)
        return Response(
            {'valid': False, 'detail': 'Licence mobile invalide ou inactive.'},
            status=status.HTTP_403_FORBIDDEN,
        )
