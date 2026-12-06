"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : chantiers
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Écrans des chantiers : liste (registre des installations), fiche, création, modification,
              changement de statut et documents. Réservés à la gestion.
"""

import csv

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

from accounts.views import is_management_staff
from .forms import (ChantierDocumentForm, ChantierForm, FirestopSystemForm, PositionForm, StandardTextForm,
                    SystemDocumentForm, ZoneForm)
from .models import Chantier, FirestopSystem, Position, StandardText, Zone

TABS = ('overview', 'releve', 'documents')
ACTION_MESSAGES = {
    'start': gettext_lazy("Chantier en cours."),
    'finish': gettext_lazy("Travaux terminés."),
    'reopen': gettext_lazy("Chantier remis en cours."),
}


def _filtered_chantiers(request):
    """Chantiers filtrés par la recherche (?q=), le statut (?status=) et la marque BOSEC (?bosec=1)."""
    chantiers = Chantier.objects.select_related('client', 'building', 'building__client')
    q = request.GET.get('q', '').strip()
    if q:
        chantiers = chantiers.filter(
            Q(reference__icontains=q) | Q(name__icontains=q) | Q(client__name__icontains=q)
            | Q(building__name__icontains=q) | Q(building__city__icontains=q)
        )
    status = request.GET.get('status', '')
    if status in dict(Chantier.STATUS_CHOICES):
        chantiers = chantiers.filter(status=status)
    else:
        status = ''
    bosec = request.GET.get('bosec') == '1'
    if bosec:
        chantiers = chantiers.filter(bosec=True)
    return chantiers, {'q': q, 'status': status, 'bosec': bosec}


@login_required
@user_passes_test(is_management_staff)
def chantier_list(request):
    """Liste des chantiers ; ?export=csv : registre des installations au format CSV."""
    chantiers, filters = _filtered_chantiers(request)
    if request.GET.get('export') == 'csv':
        return _registry_csv(chantiers)
    page_obj = Paginator(chantiers, 20).get_page(request.GET.get('page'))
    return render(request, 'chantiers/chantier_list.html', {
        'page_obj': page_obj, 'status_choices': Chantier.STATUS_CHOICES, **filters,
    })


def _registry_csv(chantiers):
    """Registre des installations : une ligne par chantier (séparateur « ; » pour Excel)."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="registre-chantiers-{timezone.localdate():%Y%m%d}.csv"'
    response.write('﻿')  # BOM : accents lisibles dans Excel
    writer = csv.writer(response, delimiter=';')
    writer.writerow([_("Référence"), _("Chantier"), _("Client (donneur d'ordre)"), _("Lieu"), _("Adresse du lieu"),
                     _("Statut"), _("Sous marque BOSEC"), _("Expert"), _("Début prévu"), _("Fin prévue"), _("Créé le")])
    for chantier in chantiers:
        writer.writerow([
            chantier.reference, chantier.name, chantier.client.name, chantier.building.name, chantier.building.address,
            chantier.get_status_display(), _("Oui") if chantier.bosec else _("Non"), chantier.expert_name,
            chantier.planned_start.strftime('%d/%m/%Y') if chantier.planned_start else '',
            chantier.planned_end.strftime('%d/%m/%Y') if chantier.planned_end else '',
            timezone.localtime(chantier.created_at).strftime('%d/%m/%Y'),
        ])
    return response


@login_required
@user_passes_test(is_management_staff)
def chantier_create(request):
    form = ChantierForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        chantier = form.save(commit=False)
        chantier.created_by = request.user
        chantier.save()
        messages.success(request, _("Chantier %(reference)s créé.") % {'reference': chantier.reference})
        return redirect('chantier_detail', pk=chantier.pk)
    return render(request, 'chantiers/chantier_form.html', {'form': form, 'title': _("Nouveau chantier")})


@login_required
@user_passes_test(is_management_staff)
def chantier_update(request, pk):
    chantier = get_object_or_404(Chantier, pk=pk)
    if chantier.is_locked:
        messages.error(request, _("Chantier réceptionné : il ne peut plus être modifié."))
        return redirect('chantier_detail', pk=pk)
    form = ChantierForm(request.POST or None, instance=chantier)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _("Chantier mis à jour."))
        return redirect('chantier_detail', pk=pk)
    return render(request, 'chantiers/chantier_form.html', {
        'form': form, 'chantier': chantier, 'title': _("Modifier le chantier %(reference)s") % {'reference': chantier.reference},
    })


@login_required
@user_passes_test(is_management_staff)
def chantier_detail(request, pk):
    chantier = get_object_or_404(Chantier.objects.select_related('client', 'building', 'building__client', 'created_by'), pk=pk)
    tab = request.GET.get('tab', 'overview')
    if tab not in TABS:
        tab = 'overview'
    return render(request, 'chantiers/chantier_detail.html', {
        'chantier': chantier,
        'tab': tab,
        'documents': chantier.documents.select_related('uploaded_by'),
        'document_form': ChantierDocumentForm(),
        **(_releve_context(chantier) if tab == 'releve' else {'zone_count': chantier.zones.count()}),
    })


def _releve_context(chantier):
    zones = list(chantier.zones.prefetch_related(
        Prefetch('positions', queryset=Position.objects.select_related('system'))))
    for zone in zones:
        zone.total_quantity = sum(position.quantity for position in zone.positions.all())
    return {
        'zones': zones,
        'zone_count': len(zones),
        'position_count': sum(len(zone.positions.all()) for zone in zones),
        'total_quantity': sum(zone.total_quantity for zone in zones),
        'zone_form': ZoneForm(),
        'position_form': PositionForm(),
        'standard_texts': StandardText.objects.filter(is_active=True),
        'system_ratings': _system_ratings(),
    }


def _system_ratings():
    """Classements possibles par système, pour limiter la liste dans le formulaire de position."""
    return {str(pk): ratings for pk, ratings in FirestopSystem.objects.values_list('pk', 'fire_ratings')}


@login_required
@user_passes_test(is_management_staff)
@require_POST
def chantier_status(request, pk, action):
    chantier = get_object_or_404(Chantier, pk=pk)
    try:
        chantier.apply_action(action)
    except ValueError:
        messages.error(request, _("Ce changement de statut n'est pas possible."))
    else:
        messages.success(request, ACTION_MESSAGES[action])
    return redirect('chantier_detail', pk=pk)


@login_required
@user_passes_test(is_management_staff)
@require_POST
def chantier_document_add(request, pk):
    chantier = get_object_or_404(Chantier, pk=pk)
    url = reverse('chantier_detail', args=[pk]) + '?tab=documents'
    if chantier.is_locked:
        messages.error(request, _("Chantier réceptionné : il ne peut plus être modifié."))
        return redirect(url)
    form = ChantierDocumentForm(request.POST, request.FILES)
    if form.is_valid():
        document = form.save(commit=False)
        document.chantier = chantier
        document.uploaded_by = request.user
        document.save()
        messages.success(request, _("Document ajouté."))
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect(url)


# --- Catalogue des systèmes ---------------------------------------------------------------

@login_required
@user_passes_test(is_management_staff)
def system_list(request):
    """Catalogue : recherche, filtre par catégorie, actifs par défaut (?archived=1 : archivés)."""
    archived = request.GET.get('archived') == '1'
    systems = FirestopSystem.objects.filter(is_active=not archived).prefetch_related('documents')
    q = request.GET.get('q', '').strip()
    if q:
        systems = systems.filter(Q(manufacturer__icontains=q) | Q(name__icontains=q) | Q(variant__icontains=q)
                                 | Q(eta_reference__icontains=q))
    category = request.GET.get('category', '')
    if category in dict(FirestopSystem.CATEGORY_CHOICES):
        systems = systems.filter(category=category)
    else:
        category = ''
    return render(request, 'chantiers/system_list.html', {
        'systems': systems, 'q': q, 'category': category, 'archived': archived,
        'category_choices': FirestopSystem.CATEGORY_CHOICES,
    })


def _system_form(request, system=None):
    form = FirestopSystemForm(request.POST or None, instance=system)
    if request.method == 'POST' and form.is_valid():
        system = form.save()
        messages.success(request, _("Système enregistré."))
        return redirect('system_detail', pk=system.pk)
    manufacturers = FirestopSystem.objects.values_list('manufacturer', flat=True).distinct().order_by('manufacturer')
    return render(request, 'chantiers/system_form.html', {
        'form': form, 'system': system, 'manufacturers': manufacturers,
        'title': _("Modifier le système") if system else _("Nouveau système"),
    })


@login_required
@user_passes_test(is_management_staff)
def system_create(request):
    return _system_form(request)


@login_required
@user_passes_test(is_management_staff)
def system_update(request, pk):
    return _system_form(request, get_object_or_404(FirestopSystem, pk=pk))


@login_required
@user_passes_test(is_management_staff)
def system_detail(request, pk):
    system = get_object_or_404(FirestopSystem, pk=pk)
    return render(request, 'chantiers/system_detail.html', {
        'system': system,
        'current_ids': {document.pk for document in system.current_documents()},
        'documents': system.documents.select_related('uploaded_by'),
        'document_form': SystemDocumentForm(),
    })


@login_required
@user_passes_test(is_management_staff)
@require_POST
def system_archive(request, pk, action):
    system = get_object_or_404(FirestopSystem, pk=pk)
    system.is_active = action == 'restore'
    system.save(update_fields=['is_active'])
    messages.success(request, _("Système remis au catalogue.") if system.is_active else _("Système archivé."))
    return redirect('system_detail', pk=pk)


@login_required
@user_passes_test(is_management_staff)
@require_POST
def system_document_add(request, pk):
    system = get_object_or_404(FirestopSystem, pk=pk)
    form = SystemDocumentForm(request.POST, request.FILES)
    if form.is_valid():
        document = form.save(commit=False)
        document.system = system
        document.uploaded_by = request.user
        document.save()
        messages.success(request, _("Document ajouté."))
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect('system_detail', pk=pk)


# --- Relevé : zones et positions ----------------------------------------------------------

def _releve_url(chantier, anchor=''):
    return reverse('chantier_detail', args=[chantier.pk]) + '?tab=releve' + (f'#{anchor}' if anchor else '')


def _editable_chantier(request, chantier):
    """Un chantier réceptionné ne se modifie plus : message et False."""
    if chantier.is_locked:
        messages.error(request, _("Chantier réceptionné : il ne peut plus être modifié."))
        return False
    return True


def _form_errors(request, form):
    for field, errors in form.errors.items():
        label = form.fields[field].label if field in form.fields else ''
        for error in errors:
            messages.error(request, f"{label} : {error}" if label else error)


@login_required
@user_passes_test(is_management_staff)
@require_POST
def zone_add(request, pk):
    chantier = get_object_or_404(Chantier, pk=pk)
    if not _editable_chantier(request, chantier):
        return redirect(_releve_url(chantier))
    form = ZoneForm(request.POST)
    if form.is_valid():
        zone = form.save(commit=False)
        zone.chantier = chantier
        zone.save()
        messages.success(request, _("Zone %(code)s ajoutée.") % {'code': zone.code})
        return redirect(_releve_url(chantier, f'zone-{zone.pk}'))
    _form_errors(request, form)
    return redirect(_releve_url(chantier))


@login_required
@user_passes_test(is_management_staff)
def zone_update(request, pk):
    zone = get_object_or_404(Zone.objects.select_related('chantier'), pk=pk)
    chantier = zone.chantier
    if not _editable_chantier(request, chantier):
        return redirect(_releve_url(chantier))
    form = ZoneForm(request.POST or None, instance=zone)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _("Zone mise à jour."))
        return redirect(_releve_url(chantier, f'zone-{zone.pk}'))
    return render(request, 'chantiers/releve_form.html', {
        'form': form, 'chantier': chantier, 'title': _("Zone %(code)s") % {'code': zone.code},
        'delete_url': reverse('zone_delete', args=[zone.pk])
        if chantier.status == 'preparation' and not zone.positions.exists() else None,
    })


@login_required
@user_passes_test(is_management_staff)
@require_POST
def zone_delete(request, pk):
    zone = get_object_or_404(Zone.objects.select_related('chantier'), pk=pk)
    chantier = zone.chantier
    if chantier.status != 'preparation' or zone.positions.exists():
        messages.error(request, _("Seule une zone vide d'un chantier en préparation peut être supprimée."))
    else:
        zone.delete()
        messages.success(request, _("Zone supprimée."))
    return redirect(_releve_url(chantier))


@login_required
@user_passes_test(is_management_staff)
@require_POST
def position_add(request, pk):
    zone = get_object_or_404(Zone.objects.select_related('chantier'), pk=pk)
    chantier = zone.chantier
    if not _editable_chantier(request, chantier):
        return redirect(_releve_url(chantier))
    form = PositionForm(request.POST, instance=Position(zone=zone, created_by=request.user))
    if form.is_valid():
        position = form.save()
        messages.success(request, _("Position %(code)s ajoutée.") % {'code': position.code})
    else:
        _form_errors(request, form)
    return redirect(_releve_url(chantier, f'zone-{zone.pk}'))


@login_required
@user_passes_test(is_management_staff)
def position_update(request, pk):
    position = get_object_or_404(Position.objects.select_related('zone__chantier'), pk=pk)
    chantier = position.zone.chantier
    if not _editable_chantier(request, chantier):
        return redirect(_releve_url(chantier))
    form = PositionForm(request.POST or None, instance=position)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _("Position %(code)s mise à jour.") % {'code': position.code})
        return redirect(_releve_url(chantier, f'zone-{position.zone_id}'))
    return render(request, 'chantiers/releve_form.html', {
        'form': form, 'chantier': chantier, 'title': _("Position %(code)s") % {'code': position.code},
        'standard_texts': StandardText.objects.filter(is_active=True),
        'system_ratings': _system_ratings(),
        'delete_url': reverse('position_delete', args=[position.pk]) if chantier.status == 'preparation' else None,
    })


@login_required
@user_passes_test(is_management_staff)
@require_POST
def position_delete(request, pk):
    position = get_object_or_404(Position.objects.select_related('zone__chantier'), pk=pk)
    chantier = position.zone.chantier
    if chantier.status != 'preparation':
        messages.error(request, _("Une position ne peut être supprimée que tant que le chantier est en préparation."))
    else:
        code = position.code
        position.delete()
        messages.success(request, _("Position %(code)s supprimée.") % {'code': code})
    return redirect(_releve_url(chantier, f'zone-{position.zone_id}'))


# --- Textes types -------------------------------------------------------------------------

@login_required
@user_passes_test(is_management_staff)
def standard_text_list(request):
    form = StandardTextForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _("Texte type ajouté."))
        return redirect('standard_text_list')
    return render(request, 'chantiers/standard_text_list.html', {
        'form': form, 'texts': StandardText.objects.all(),
    })


@login_required
@user_passes_test(is_management_staff)
@require_POST
def standard_text_toggle(request, pk):
    text = get_object_or_404(StandardText, pk=pk)
    text.is_active = not text.is_active
    text.save(update_fields=['is_active'])
    return redirect('standard_text_list')
