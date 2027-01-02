"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.2
Description : Vues pour la gestion des utilisateurs dans l'admin custom. Accès par permissions Django
              (accounts/permissions.py) ; tout changement de droits (rôle, statuts, groupes, permissions,
              droits temporaires, rôles) passe par les règles du service des droits (accounts/rights.py).
              Phase 10 : fiche utilisateur (droits effectifs, droits temporaires, historique) et rôles (groupes).
"""

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _, ngettext
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from . import permissions as perms
from . import rights
from .forms import (CustomUserCreateForm, CustomUserForm, GroupForm, ProfileForm, ProfilePasswordForm,
                    TemporaryGrantForm, UserPasswordForm)
from .models import CustomUser, PermissionChange, TemporaryGrant, technician_blockers
from .permissions import has_permissions, login_only, require_permission, uses_technician_portal
from .rights_display import effective_rights

# Filtres de statut de la liste des utilisateurs.
STATUS_FILTERS = {
    'active': Q(is_active=True),
    'inactive': Q(is_active=False),
    'superuser': Q(is_superuser=True),
    'field_worker': Q(is_field_worker=True),
}
HISTORY_PAGE_SIZE = 50


def _save_account(request, form):
    """
    Enregistre le compte et ses droits en une transaction, après les règles anti-escalade ; un refus devient une
    erreur du formulaire et rien n'est enregistré.
    """
    values = form.rights_values()
    try:
        rights.check_account_save(request.user, form.instance, **values)
    except rights.RightsError as error:
        form.add_error(None, str(error))
        return None
    with transaction.atomic():
        user = form.save()
        rights.apply_account_rights(request.user, user, groups=values['groups'], permissions=values['permissions'])
    return user


@require_permission(perms.USER_VIEW)
def user_list(request):
    """
    Liste des utilisateurs du système : groupes, statuts, dernière connexion ; filtres par groupe et par statut.
    """
    users = (CustomUser.objects.filter(is_deleted=False).order_by('username')
             .prefetch_related(Prefetch('groups', queryset=Group.objects.order_by('name'))))
    group_filter = request.GET.get('group', '')
    if group_filter.isdigit():
        users = users.filter(groups__pk=int(group_filter))
    status_filter = request.GET.get('status', '')
    if status_filter in STATUS_FILTERS:
        users = users.filter(STATUS_FILTERS[status_filter])
    context = {
        'users': users.distinct(),
        'groups': Group.objects.order_by('name'),
        'group_filter': group_filter,
        'status_filter': status_filter,
        'page_title': _("Utilisateurs du système"),
    }
    return render(request, 'accounts/user_list.html', context)


def _render_user_detail(request, user, grant_form=None, status=200):
    actor = request.user
    can_view_temporary = has_permissions(actor, (perms.TEMPORARY_GRANT_VIEW,))
    # Ses propres droits, ou ceux d'un superutilisateur pour qui ne l'est pas : rien à accorder ni à révoquer.
    can_manage_rights = (has_permissions(actor, (perms.MANAGE_USER_PERMISSIONS,))
                         and rights.rights_lock_reason(actor, user) is None)
    context = {
        'shown_user': user,
        'groups': user.groups.order_by('name'),
        'modules': effective_rights(user),
        'can_change': has_permissions(actor, (perms.USER_CHANGE,)),
        'can_change_password': _can_change_password(actor, user),
        'can_view_temporary': can_view_temporary,
        'can_manage_temporary': can_view_temporary and can_manage_rights,
        'can_view_history': has_permissions(actor, (perms.PERMISSION_CHANGE_VIEW,)),
        'page_title': user.get_full_name() or user.username,
    }
    if grant_form is not None and not context['can_manage_temporary']:
        # Formulaire refusé sans être affiché (droits en lecture seule) : le motif passe par un message.
        for error in grant_form.non_field_errors():
            messages.error(request, error)
    if can_view_temporary:
        now = timezone.now()
        grants = TemporaryGrant.objects.filter(user=user).select_related(
            'group', 'permission__content_type', 'granted_by', 'revoked_by')
        context['current_grants'] = grants.filter(revoked_at__isnull=True, ends_at__gt=now).order_by('starts_at')
        context['past_grants'] = grants.filter(Q(revoked_at__isnull=False) | Q(ends_at__lte=now)).order_by('-ends_at')
        context['now'] = now
        if context['can_manage_temporary']:
            context['grant_form'] = grant_form or TemporaryGrantForm()
    if context['can_view_history']:
        history = PermissionChange.objects.filter(user=user)
        context['history'] = Paginator(history, HISTORY_PAGE_SIZE).get_page(request.GET.get('page'))
    return render(request, 'accounts/user_detail.html', context, status=status)


@require_permission(perms.USER_VIEW)
def user_detail(request, pk):
    """
    Fiche d'un utilisateur : identité, statuts, groupes, droits effectifs par module avec leur origine ; droits
    temporaires (view_temporarygrant) et historique des droits (view_permissionchange).
    """
    return _render_user_detail(request, get_object_or_404(CustomUser, pk=pk, is_deleted=False))


@require_permission(perms.USER_VIEW, perms.TEMPORARY_GRANT_VIEW, perms.MANAGE_USER_PERMISSIONS)
@require_POST
def temporary_grant_create(request, pk):
    """Attribution d'un droit temporaire (D14), par le service des droits."""
    user = get_object_or_404(CustomUser, pk=pk, is_deleted=False)
    form = TemporaryGrantForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            rights.grant_temporary(request.user, user, group=data['group'], permission=data['permission'],
                                   starts_at=data['starts_at'], ends_at=data['ends_at'], reason=data['reason'])
        except rights.RightsError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Droit temporaire accordé."))
            return redirect('user_detail', pk=user.pk)
    return _render_user_detail(request, user, grant_form=form)


@require_permission(perms.USER_VIEW, perms.TEMPORARY_GRANT_VIEW, perms.MANAGE_USER_PERMISSIONS)
@require_POST
def temporary_grant_revoke(request, pk, grant_pk):
    """Révocation anticipée d'un droit temporaire (D14), par le service des droits."""
    grant = get_object_or_404(TemporaryGrant, pk=grant_pk, user__pk=pk)
    try:
        rights.revoke_temporary(request.user, grant)
    except rights.RightsError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Droit temporaire révoqué."))
    return redirect('user_detail', pk=pk)

@require_permission(perms.USER_ADD)
def user_create(request):
    """
    Création d'un nouvel utilisateur.
    """
    if request.method == 'POST':
        form = CustomUserCreateForm(request.POST, actor=request.user)
        if form.is_valid() and (user := _save_account(request, form)):
            messages.success(request, _("Utilisateur %(username)s créé avec succès.") % {'username': user.username})
            return redirect('user_detail', pk=user.pk)
    else:
        form = CustomUserCreateForm(actor=request.user)
    
    context = {
        'form': form,
        'page_title': _("Nouvel Utilisateur")
    }
    return render(request, 'accounts/user_form.html', context)

@require_permission(perms.USER_CHANGE, perms.USER_VIEW)
def user_edit(request, pk):
    """
    Édition d'un utilisateur existant ; ramène à sa fiche (d'où la lecture des comptes, exigée aussi).
    """
    user_to_edit = get_object_or_404(CustomUser, pk=pk)
    if request.method == 'POST':
        form = CustomUserForm(request.POST, instance=user_to_edit, actor=request.user)
        if form.is_valid() and _save_account(request, form):
            messages.success(request, _("Utilisateur %(username)s mis à jour.") % {'username': user_to_edit.username})
            if reason := form.ignored_rights():
                messages.warning(request, _("Droits non modifiés : %(reason)s") % {'reason': reason})
            return redirect('user_detail', pk=user_to_edit.pk)
    else:
        form = CustomUserForm(instance=user_to_edit, actor=request.user)
    
    context = {
        'form': form,
        'user_to_edit': user_to_edit,
        'can_change_password': _can_change_password(request.user, user_to_edit),
        'page_title': _("Modifier %(username)s") % {'username': user_to_edit.username}
    }
    return render(request, 'accounts/user_form.html', context)


def _can_change_password(actor, user):
    """Bouton « Changer le mot de passe » : autre compte que le sien, dont on possède tous les droits."""
    return (actor.pk != user.pk and has_permissions(actor, (perms.USER_CHANGE, perms.USER_VIEW))
            and rights.password_lock_reason(actor, user) is None)


@sensitive_post_parameters()
@require_permission(perms.USER_CHANGE, perms.USER_VIEW)
def user_password(request, pk):
    """
    Nouveau mot de passe d'un autre utilisateur ; ses sessions ouvertes sont fermées. Le sien se change dans
    « Mon profil », où l'ancien mot de passe est exigé.
    """
    user = get_object_or_404(CustomUser, pk=pk, is_deleted=False)
    if user == request.user:
        return redirect('my_profile')
    reason = rights.password_lock_reason(request.user, user)
    if reason:
        raise PermissionDenied(reason)
    form = UserPasswordForm(user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _("Mot de passe modifié."))
        return redirect('user_detail', pk=user.pk)
    return render(request, 'accounts/user_password.html', {
        'form': form, 'shown_user': user, 'page_title': _("Changer le mot de passe")})


@require_permission(perms.USER_DELETE)
@require_POST
def user_delete(request, pk):
    """
    Suppression logique d'un utilisateur (compte désactivé, historique conservé). Refusée pour
    un technicien qui a encore des interventions planifiées ou en cours.
    """
    user_to_delete = get_object_or_404(CustomUser, pk=pk)
    open_count = user_to_delete.open_ticket_count()
    if user_to_delete == request.user:
        messages.error(request, _("Vous ne pouvez pas vous supprimer vous-même."))
    elif technician_blockers(user_to_delete, 'delete'):
        for message in technician_blockers(user_to_delete, 'delete'):
            messages.error(request, message)
    elif (refusal := _delete_refusal(request.user, user_to_delete)):
        messages.error(request, refusal)
    elif open_count:
        messages.error(request, ngettext(
            "Ce technicien a encore %(count)s intervention planifiée ou en cours : réassignez-la avant de supprimer son compte.",
            "Ce technicien a encore %(count)s interventions planifiées ou en cours : réassignez-les avant de supprimer son compte.",
            open_count,
        ) % {'count': open_count})
    else:
        user_to_delete.soft_delete()
        messages.success(request, _("Utilisateur %(username)s supprimé.") % {'username': user_to_delete.username})
    return redirect('user_list')


def _delete_refusal(actor, user):
    """La suppression logique désactive le compte : mêmes règles qu'une désactivation."""
    try:
        rights.check_user_change(actor, user, flags={'is_active': False})
    except rights.RightsError as error:
        return str(error)
    return None


@login_only
def my_profile(request):
    """
    « Mon profil » de l'utilisateur connecté (administrateur ou gestionnaire) : ses données de compte,
    modification de ses nom, prénom et e-mail, changement de son mot de passe.
    Qui a l'interface technicien sans le tableau de bord est renvoyé vers le profil de son interface terrain.
    """
    if uses_technician_portal(request.user):
        return redirect('technician_profile')

    profile_form = ProfileForm(instance=request.user)
    password_form = ProfilePasswordForm(request.user)

    if request.method == 'POST':
        if request.POST.get('action') == 'password':
            password_form = ProfilePasswordForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                # Garde la session ouverte après le changement de mot de passe.
                update_session_auth_hash(request, user)
                messages.success(request, _("Mot de passe modifié."))
                return redirect('my_profile')
        else:
            profile_form = ProfileForm(request.POST, instance=request.user)
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, _("Profil mis à jour."))
                return redirect('my_profile')

    return render(request, 'accounts/profile.html', {
        'profile_form': profile_form,
        'password_form': password_form,
        'page_title': "Mon profil",
    })


# --- Rôles (groupes) ---

@require_permission(perms.GROUP_VIEW)
def group_list(request):
    """Rôles : nom, membres (comptes non supprimés), nombre de permissions ; rôles par défaut signalés."""
    groups = Group.objects.order_by('name').annotate(
        members=Count('user', filter=Q(user__is_deleted=False), distinct=True),
        permission_count=Count('permissions', distinct=True))
    return render(request, 'accounts/group_list.html', {
        'groups': groups,
        'default_names': rights.DEFAULT_GROUP_NAMES,
        'can_manage': has_permissions(request.user, (perms.MANAGE_GROUPS,)),
        'page_title': _("Rôles"),
    })


def _group_form(request, group):
    form = GroupForm(request.POST or None, instance=group, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        permissions = form.wanted_permissions()
        try:
            rights.check_group_save(request.user, form.instance, permissions)
        except rights.RightsError as error:
            form.add_error(None, str(error))
        else:
            with transaction.atomic():
                group = form.save()
                rights.apply_group_permissions(request.user, group, permissions)
            messages.success(request, _("Rôle %(name)s enregistré.") % {'name': group.name})
            return redirect('group_list')
    title = _("Modifier le rôle %(name)s") % {'name': group.name} if group.pk else _("Nouveau rôle")
    return render(request, 'accounts/group_form.html', {'form': form, 'group': group, 'page_title': title})


@require_permission(perms.GROUP_VIEW, perms.MANAGE_GROUPS)
def group_create(request):
    """Création d'un rôle et de sa grille de permissions (on n'accorde que ce qu'on possède)."""
    return _group_form(request, Group())


@require_permission(perms.GROUP_VIEW, perms.MANAGE_GROUPS)
def group_edit(request, pk):
    """Renommage (sauf rôle par défaut) et grille de permissions d'un rôle dont on n'est pas membre."""
    return _group_form(request, get_object_or_404(Group, pk=pk))


@require_permission(perms.GROUP_VIEW, perms.MANAGE_GROUPS)
@require_POST
def group_delete(request, pk):
    """Suppression d'un rôle : refusée pour un rôle par défaut, un rôle attribué ou un droit temporaire en cours."""
    group = get_object_or_404(Group, pk=pk)
    try:
        rights.delete_group(request.user, group)
    except rights.RightsError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Rôle %(name)s supprimé.") % {'name': group.name})
    return redirect('group_list')
