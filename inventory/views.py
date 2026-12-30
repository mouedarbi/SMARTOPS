"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : inventory
Auteur : Mohamed Ouedarbi
Version : 1.3
Description : Vues CRUD pour la gestion des clients, lieux, équipements et types. Accès par permissions Django
              (accounts/permissions.py) ; le rapport public et son QR code restent publics.
"""

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib import messages
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from accounts import permissions as perms
from accounts.permissions import require_permission
from .models import Client, Building, Equipment, EquipmentType, EquipmentTypeField
from .forms import ClientForm, LeadForm, BuildingForm, EquipmentForm, EquipmentTypeForm, EquipmentTypeFieldForm
from .services import ArchiveError, MANUAL_TRANSITIONS, StatusError, archive, change_status, restore

# Filtre d'archivage des listes (?archived=) : actifs par défaut, archivés (« 1 ») ou tous (« all »).
ARCHIVED_FILTERS = ('', '1', 'all')


def filter_archived(queryset, request):
    """Applique le filtre ?archived= à une liste ; retourne (queryset, valeur du filtre)."""
    archived = request.GET.get('archived', '')
    if archived not in ARCHIVED_FILTERS:
        archived = ''
    if archived == '':
        queryset = queryset.filter(is_active=True)
    elif archived == '1':
        queryset = queryset.filter(is_active=False)
    return queryset, archived


def toggle_archive(request, obj, action, redirect_name):
    """Archive ou réactive `obj` (POST), avec un message de succès ou de refus, puis revient sur sa fiche."""
    try:
        if action == 'archive':
            archive(obj)
            messages.success(request, _("%(name)s archivé. Son historique reste consultable.") % {'name': obj.name})
        else:
            restore(obj)
            messages.success(request, _("%(name)s réactivé.") % {'name': obj.name})
    except ArchiveError as error:
        messages.error(request, str(error))
    return redirect(redirect_name, pk=obj.pk)


@require_permission(perms.CLIENT_CHANGE, perms.CLIENT_VIEW)
@require_POST
def client_archive_view(request, pk, action):
    """Archive (avec ses lieux et appareils) ou réactive un client."""
    return toggle_archive(request, get_object_or_404(Client, pk=pk), action, 'client_detail')


@require_permission(perms.BUILDING_CHANGE, perms.BUILDING_VIEW)
@require_POST
def building_archive_view(request, pk, action):
    """Archive (avec ses appareils) ou réactive un lieu."""
    return toggle_archive(request, get_object_or_404(Building.objects.select_related('client'), pk=pk), action, 'building_detail')


@require_permission(perms.EQUIPMENT_CHANGE, perms.EQUIPMENT_VIEW)
@require_POST
def equipment_archive_view(request, pk, action):
    """Archive ou réactive un appareil."""
    return toggle_archive(request, get_object_or_404(Equipment.objects.select_related('building'), pk=pk), action, 'equipment_detail')

# --- VUES CLIENT ---

def _search_clients(clients, q):
    from django.db.models import Q
    if not q:
        return clients
    query = (Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q)
             | Q(vat_number__icontains=q) | Q(contact_name__icontains=q))
    number = q.upper().removeprefix(f"{Client.NUMBER_PREFIX}-").lstrip('0')
    if number.isdigit():
        query |= Q(number=int(number))
    return clients.filter(query)


@require_permission(perms.CLIENT_VIEW)
def client_list_view(request):
    """Liste les clients (statut client seulement) avec recherche, tri et pagination."""
    from django.core.paginator import Paginator

    clients, archived = filter_archived(Client.objects.filter(status='client'), request)
    q = request.GET.get('q', '').strip()
    clients = _search_clients(clients, q)

    # Tri
    sort_by = request.GET.get('sort', 'created_at')
    order = request.GET.get('order', 'desc')
    if sort_by in ['name', 'created_at', 'number']:
        prefix = '-' if order == 'desc' else ''
        clients = clients.order_by(f"{prefix}{sort_by}")
    else:
        clients = clients.order_by('-created_at')

    paginator = Paginator(clients, 10)  # 10 clients par page
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'inventory/client_list.html', {
        'page_obj': page_obj,
        'archived': archived,
        'q': q,
        'sort': sort_by,
        'order': order
    })


# Filtres de la liste des leads et prospects : « en cours » (leads + prospects) par défaut.
LEAD_FILTERS = {
    '': ('lead', 'prospect'),
    'lead': ('lead',),
    'prospect': ('prospect',),
    'lost': ('lost',),
    'abandoned': ('abandoned',),
    'all': Client.PIPELINE_STATUSES,
}


@require_permission(perms.CLIENT_VIEW)
def lead_list_view(request):
    """Leads et prospects (et leurs sorties perdu / abandonné), avec recherche et pagination."""
    from django.core.paginator import Paginator

    status = request.GET.get('status', '')
    if status not in LEAD_FILTERS:
        status = ''
    leads = Client.objects.filter(status__in=LEAD_FILTERS[status], is_active=True)
    q = request.GET.get('q', '').strip()
    leads = _search_clients(leads, q).order_by('-created_at')
    page_obj = Paginator(leads, 20).get_page(request.GET.get('page'))
    return render(request, 'inventory/lead_list.html', {
        'page_obj': page_obj, 'q': q, 'status': status,
        'status_filters': [('', _("En cours")), ('lead', _("Leads")), ('prospect', _("Prospects")),
                           ('lost', _("Perdus")), ('abandoned', _("Abandonnés")), ('all', _("Tous"))],
    })


@require_permission(perms.CLIENT_ADD, perms.CLIENT_VIEW)
def lead_create_view(request):
    """Encode un lead : seul le nom est obligatoire."""
    form = LeadForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.instance.status = 'lead'
        lead = form.save()
        messages.success(request, _("Lead créé."))
        return redirect('client_detail', pk=lead.pk)
    return render(request, 'inventory/client_form.html', {'form': form, 'title': _('Nouveau lead')})


@require_permission(perms.CLIENT_CHANGE, perms.CLIENT_VIEW)
@require_POST
def client_status_view(request, pk, status):
    """Bascule manuelle d'un lead ou d'un prospect (prospect, perdu, abandonné, réouverture)."""
    client = get_object_or_404(Client, pk=pk)
    try:
        change_status(client, status)
        messages.success(request, _("%(name)s : %(status)s.") % {'name': client.name,
                                                               'status': client.get_status_display()})
    except StatusError as error:
        messages.error(request, str(error))
    return redirect('client_detail', pk=client.pk)


@require_permission(perms.CLIENT_ADD, perms.CLIENT_VIEW)
def client_create_view(request):
    """Crée directement un client (il reçoit aussitôt son numéro)."""
    if request.method == 'POST':
        form = ClientForm(request.POST)
        if form.is_valid():
            form.instance.status = 'client'
            form.save()
            messages.success(request, _("Client créé avec succès."))
            return redirect('client_list')
    else:
        form = ClientForm()
    return render(request, 'inventory/client_form.html', {'form': form, 'title': _('Nouveau Client')})

@require_permission(perms.CLIENT_CHANGE, perms.CLIENT_VIEW)
def client_update_view(request, pk):
    """Met à jour un client, un lead ou un prospect (formulaire allégé tant qu'il n'est pas client)."""
    client = get_object_or_404(Client, pk=pk)
    form_class = ClientForm if client.is_client else LeadForm
    if request.method == 'POST':
        form = form_class(request.POST, instance=client)
        if form.is_valid():
            form.save()
            messages.success(request, _("Informations mises à jour."))
            return redirect('client_detail', pk=client.pk)
    else:
        form = form_class(instance=client)
    title = _('Modifier Client') if client.is_client else _('Modifier le lead ou le prospect')
    return render(request, 'inventory/client_form.html', {'form': form, 'title': title})

@require_permission(perms.CLIENT_VIEW)
def client_detail_view(request, pk):
    """Affiche la fiche d'un client, d'un lead ou d'un prospect et ses lieux associés."""
    client = get_object_or_404(Client, pk=pk)
    buildings = client.buildings.all().order_by('name')
    transitions = [(status, dict(Client.STATUS_CHOICES)[status])
                   for status in MANUAL_TRANSITIONS.get(client.status, ())]
    return render(request, 'inventory/client_detail.html', {
        'client': client,
        'buildings': buildings,
        'transitions': transitions,
        'page_title': f"Détails Client - {client.name}"
    })

# --- VUES LIEU ---

@require_permission(perms.BUILDING_VIEW)
def building_list_view(request):
    """Liste les lieux enregistrés avec recherche, tri et pagination."""
    from django.db.models import Q
    from django.core.paginator import Paginator
    
    buildings, archived = filter_archived(Building.objects.all(), request)
    
    # Recherche
    q = request.GET.get('q', '').strip()
    if q:
        buildings = buildings.filter(
            Q(name__icontains=q) |
            Q(address__icontains=q) |
            Q(client__name__icontains=q)
        )
        
    # Tri
    sort_by = request.GET.get('sort', 'name')
    order = request.GET.get('order', 'asc')
    
    if sort_by in ['name', 'client__name']:
        prefix = '-' if order == 'desc' else ''
        # select_related pour optimiser les performances de requete
        buildings = buildings.select_related('client').order_by(f"{prefix}{sort_by}")
    else:
        buildings = buildings.select_related('client').order_by('name')
        
    # Pagination
    paginator = Paginator(buildings, 10)  # 10 lieux par page
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    return render(request, 'inventory/building_list.html', {
        'page_obj': page_obj,
        'archived': archived,
        'q': q,
        'sort': sort_by,
        'order': order
    })

@require_permission(perms.BUILDING_ADD, perms.BUILDING_VIEW, perms.CLIENT_VIEW)
def building_create_view(request):
    """Crée un lieu pour le client passé dans l'URL (?client=), depuis la fiche de ce client."""
    client_id = request.GET.get('client') or ''
    client = Client.objects.filter(pk=client_id).first() if client_id.isdigit() else None
    if client is None:
        messages.warning(request, _("Un lieu se crée depuis la fiche de son client."))
        return redirect('building_list')
    if not client.is_active:
        messages.error(request, _("Ce client est archivé : réactivez-le avant d'y ajouter un lieu."))
        return redirect('client_detail', pk=client.pk)
    form = BuildingForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        building = form.save(commit=False)
        building.client = client
        building.save()
        form.save_module_fields(building)
        messages.success(request, _("Lieu créé avec succès."))
        return redirect('client_detail', pk=client.pk)
    return render(request, 'inventory/building_form.html', {
        'form': form, 'title': _('Nouveau lieu'), 'client': client,
        'cancel_url': reverse('client_detail', args=[client.pk]),
    })

@require_permission(perms.BUILDING_CHANGE, perms.BUILDING_VIEW)
def building_update_view(request, pk):
    """Met à jour un lieu existant."""
    building = get_object_or_404(Building.objects.select_related('client'), pk=pk)
    if request.method == 'POST':
        form = BuildingForm(request.POST, instance=building)
        if form.is_valid():
            form.save()
            messages.success(request, _("Informations du lieu mises à jour."))
            return redirect('building_list')
    else:
        form = BuildingForm(instance=building)
    return render(request, 'inventory/building_form.html', {
        'form': form, 'title': _('Modifier le lieu'), 'client': building.client,
        'cancel_url': reverse('building_detail', args=[building.pk]),
    })

# --- VUES ÉQUIPEMENT ---

@require_permission(perms.EQUIPMENT_VIEW)
def equipment_list_view(request):
    """Liste les équipements enregistrés avec recherche, tri et pagination."""
    from django.db.models import Q
    from django.core.paginator import Paginator
    
    equipments, archived = filter_archived(Equipment.objects.all(), request)
    
    # Recherche
    q = request.GET.get('q', '').strip()
    if q:
        equipments = equipments.filter(
            Q(name__icontains=q) |
            Q(serial_number__icontains=q) |
            Q(equipment_type__name__icontains=q) |
            Q(building__name__icontains=q) |
            Q(building__client__name__icontains=q)
        )
        
    # Tri
    sort_by = request.GET.get('sort', 'name')
    order = request.GET.get('order', 'asc')
    
    allowed_sorts = ['name', 'serial_number', 'equipment_type__name', 'installed_at']
    if sort_by in allowed_sorts:
        prefix = '-' if order == 'desc' else ''
        equipments = equipments.select_related('equipment_type', 'building', 'building__client').order_by(f"{prefix}{sort_by}")
    else:
        equipments = equipments.select_related('equipment_type', 'building', 'building__client').order_by('name')
        
    # Pagination
    paginator = Paginator(equipments, 20)  # 20 équipements par page
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    return render(request, 'inventory/equipment_list.html', {
        'page_obj': page_obj,
        'archived': archived,
        'q': q,
        'sort': sort_by,
        'order': order
    })

@require_permission(perms.EQUIPMENT_ADD, perms.EQUIPMENT_VIEW, perms.BUILDING_VIEW, perms.EQUIPMENT_TYPE_VIEW)
def equipment_create_view(request):
    """Crée un équipement pour le lieu passé dans l'URL (?building=), depuis la fiche de ce lieu."""
    building_id = request.GET.get('building') or ''
    building = (Building.objects.select_related('client').filter(pk=building_id).first()
                if building_id.isdigit() else None)
    if building is None:
        messages.warning(request, _("Un équipement se crée depuis la fiche de son lieu."))
        return redirect('equipment_list')
    if not building.is_active:
        messages.error(request, _("Ce lieu est archivé : réactivez-le avant d'y ajouter un appareil."))
        return redirect('building_detail', pk=building.pk)
    form = EquipmentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        equipment = form.save(commit=False)
        equipment.building = building
        equipment.save()
        form.save_module_fields(equipment)
        messages.success(request, _("Équipement créé avec succès."))
        return redirect('building_detail', pk=building.pk)
    return render(request, 'inventory/equipment_form.html', {
        'form': form, 'title': _('Nouvel Équipement'), 'building': building,
        'cancel_url': reverse('building_detail', args=[building.pk]),
    })

# --- VUES TYPE ÉQUIPEMENT ---

# Un POST invalide réaffiche la liste des types : le POST exige aussi de pouvoir la voir.
@require_permission(GET=(perms.EQUIPMENT_TYPE_VIEW,), POST=(perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_ADD))
def equipment_type_list_view(request):
    """Liste les types d'équipement."""
    types = EquipmentType.objects.all().order_by('name')
    if request.method == 'POST':
        form = EquipmentTypeForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('equipment_type_list')
    else:
        form = EquipmentTypeForm()
    return render(request, 'inventory/equipment_type_list.html', {'types': types, 'form': form})

# Un POST invalide réaffiche la fiche du type et ses champs : le POST exige aussi de pouvoir la voir.
@require_permission(GET=(perms.EQUIPMENT_TYPE_VIEW,),
                    POST=(perms.EQUIPMENT_TYPE_VIEW, perms.EQUIPMENT_TYPE_FIELD_ADD))
def equipment_type_detail_view(request, pk):
    """Détail d'un type et gestion de ses champs."""
    etype = get_object_or_404(EquipmentType, pk=pk)
    if request.method == 'POST':
        form = EquipmentTypeFieldForm(request.POST)
        if form.is_valid():
            field = form.save(commit=False)
            field.equipment_type = etype
            field.save()
            messages.success(request, _("Champ ajouté."))
            return redirect('equipment_type_detail', pk=pk)
    else:
        form = EquipmentTypeFieldForm()
    return render(request, 'inventory/equipment_type_detail.html', {'type': etype, 'form': form})

@require_permission(perms.BUILDING_VIEW)
def building_detail_view(request, pk):
    """Affiche les détails d'un lieu et la liste de ses équipements."""
    building = get_object_or_404(Building, pk=pk)
    equipments = building.equipments.all().order_by('name')
    return render(request, 'inventory/building_detail.html', {
        'building': building,
        'equipments': equipments,
        'page_title': f"Détails du lieu - {building.name}"
    })

@require_permission(perms.EQUIPMENT_VIEW)
def equipment_detail_view(request, pk):
    """Affiche les détails d'un équipement, ses attributs et ses tickets d'intervention."""
    equipment = get_object_or_404(Equipment, pk=pk)
    tickets = equipment.maintenance_tickets.all().order_by('-planned_start')[:10]
    return render(request, 'inventory/equipment_detail.html', {
        'equipment': equipment,
        'tickets': tickets,
        'page_title': f"Détails Équipement - {equipment.name}"
    })


# --- VUE PUBLIQUE / CONSULTANT (SCAN QR CODE) ---

def equipment_public_report_view(request, serial_number):
    """
    Vue publique / consultation d'audit (F12) accessible via scan QR Code, sans authentification :
    conformité de l'appareil et échéances, sans données sur le propriétaire ni les interventions.
    """
    from datetime import timedelta
    from django.utils import timezone

    equipment = get_object_or_404(Equipment.objects.select_related('equipment_type'), serial_number=serial_number)

    # Conformité : uniquement d'après la dernière maintenance préventive terminée (pas les dépannages
    # ni les urgences), valable 12 mois. La page publique ne montre ni propriétaire, ni emplacement,
    # ni interventions : les justificatifs se demandent à la société de maintenance.
    latest_maintenance = equipment.maintenance_tickets.filter(
        type='maintenance', status='done',
    ).order_by('-effective_end', '-planned_end').first()

    last_visit_date = next_due_date = None
    is_compliant = False
    if latest_maintenance:
        last_visit_date = latest_maintenance.effective_end or latest_maintenance.planned_end
        next_due_date = last_visit_date + timedelta(days=365)
        is_compliant = next_due_date > timezone.now()

    return render(request, 'inventory/equipment_public_report.html', {
        'equipment': equipment,
        'last_visit_date': last_visit_date,
        'next_due_date': next_due_date,
        'is_compliant': is_compliant,
    })


def equipment_qrcode_svg_view(request, serial_number):
    """
    Génère dynamiquement le QR Code vectoriel SVG d'un équipement.
    L'URL encodée pointe directement sur la page du rapport public.
    """
    import qrcode
    import qrcode.image.svg
    import io
    from django.http import HttpResponse
    from django.urls import reverse

    equipment = get_object_or_404(Equipment, serial_number=serial_number)
    
    # URL absolue du rapport
    report_path = reverse('equipment_public_report', kwargs={'serial_number': equipment.serial_number})
    report_url = request.build_absolute_uri(report_path)
    
    # Génération SVG vectoriel (haute définition pour impression)
    factory = qrcode.image.svg.SvgPathImage
    qr_img = qrcode.make(report_url, image_factory=factory, box_size=10, border=1)
    
    stream = io.BytesIO()
    qr_img.save(stream)
    svg_data = stream.getvalue()
    
    return HttpResponse(svg_data, content_type='image/svg+xml')


@require_permission(perms.EQUIPMENT_VIEW)
def equipment_label_view(request, pk):
    """
    Affiche une étiquette industrielle unitaire prête à imprimer
    pour un équipement avec son QR code de traçabilité.
    """
    equipment = get_object_or_404(
        Equipment.objects.select_related('equipment_type', 'building', 'building__client'),
        pk=pk
    )
    return render(request, 'inventory/equipment_label.html', {
        'equipment': equipment,
        'page_title': f"Étiquette QR - {equipment.name}"
    })


@require_permission(perms.BUILDING_VIEW, perms.EQUIPMENT_VIEW)
def building_labels_view(request, pk):
    """
    Affiche la planche d'étiquettes A4 (impression en lot / bulk)
    de tous les équipements installés dans un lieu.
    """
    building = get_object_or_404(Building.objects.select_related('client'), pk=pk)
    equipments = building.equipments.select_related('equipment_type').order_by('name')
    return render(request, 'inventory/building_labels.html', {
        'building': building,
        'equipments': equipments,
        'page_title': f"Planche QR Codes - {building.name}"
    })

