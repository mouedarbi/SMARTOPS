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
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

from accounts.views import is_management_staff
from .forms import ChantierDocumentForm, ChantierForm
from .models import Chantier

TABS = ('overview', 'documents')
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
    })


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
