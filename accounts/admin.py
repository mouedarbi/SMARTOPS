"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Administration Django des utilisateurs (rôle métier et suppression logique), des groupes et de
              l'historique des changements de droits. Les formulaires d'utilisateur et de groupe appliquent les
              règles anti-escalade du service accounts.rights ; l'historique est en lecture seule.
"""

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.contrib.auth.models import Group

from accounts import rights
from accounts.permissions import ROLE_GROUPS

from .models import CustomUser, PermissionChange, TemporaryGrant


class ActorFormMixin:
    """Donne au formulaire l'utilisateur qui l'envoie (attribut `actor`), pour les contrôles de accounts.rights."""

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        return type(form.__name__, (form,), {'actor': request.user})


class UserRightsFormMixin:
    """Applique accounts.rights.check_user_change aux groupes, permissions, drapeaux et rôle saisis."""

    actor = None

    def clean(self):
        cleaned = super().clean()
        user = self.instance
        current = CustomUser.objects.get(pk=user.pk) if user.pk else None
        old_groups = set(current.groups.all()) if current else set()
        old_permissions = set(current.user_permissions.all()) if current else set()
        new_groups = set(cleaned.get('groups', old_groups) or ())
        new_permissions = set(cleaned.get('user_permissions', old_permissions) or ())
        # Pendant la transition (P1), un rôle nouveau ou changé place l'utilisateur dans le groupe de ce rôle.
        role = cleaned.get('role')
        if role and (current is None or current.role != role):
            new_groups |= set(Group.objects.filter(name=ROLE_GROUPS.get(role)))
        flags = {name: cleaned[name] for name in rights.FLAGS if name in cleaned}
        changed_flags = {name: value for name, value in flags.items()
                         if (getattr(current, name) if current else CustomUser._meta.get_field(name).default) != value}
        if new_groups != old_groups or new_permissions != old_permissions or changed_flags:
            try:
                rights.check_user_change(self.actor, user, add_groups=new_groups - old_groups,
                                         add_permissions=new_permissions - old_permissions, flags=flags)
            except rights.RightsError as error:
                raise forms.ValidationError(str(error)) from error
        return cleaned


class RightsUserChangeForm(UserRightsFormMixin, UserChangeForm):
    pass


class RightsUserCreationForm(UserRightsFormMixin, AdminUserCreationForm):
    pass


class GroupRightsForm(forms.ModelForm):
    """Applique accounts.rights.check_group_change aux permissions saisies."""

    actor = None

    class Meta:
        model = Group
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        old = set(self.instance.permissions.all()) if self.instance.pk else set()
        new = set(cleaned.get('permissions', old) or ())
        if new != old:
            try:
                rights.check_group_change(self.actor, self.instance, add_permissions=new - old)
            except rights.RightsError as error:
                raise forms.ValidationError(str(error)) from error
        return cleaned


class CustomUserAdmin(ActorFormMixin, UserAdmin):
    """Administration des utilisateurs : ajoute le rôle métier et la suppression logique."""
    model = CustomUser
    form = RightsUserChangeForm
    add_form = RightsUserCreationForm
    list_display = ['username', 'email', 'role', 'is_staff', 'is_deleted']
    fieldsets = UserAdmin.fieldsets + (
        ('Informations Métier', {'fields': ('role', 'is_deleted', 'deleted_at')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Informations Métier', {'fields': ('role',)}),
    )
    # Suppression logique uniquement, depuis l'application (contrôle des interventions ouvertes) :
    # une suppression définitive retirerait le technicien de son historique d'interventions.
    readonly_fields = ('is_deleted', 'deleted_at')

    def has_delete_permission(self, request, obj=None):
        """Pas de suppression définitive d'un compte."""
        return False


class RightsGroupAdmin(ActorFormMixin, GroupAdmin):
    form = GroupRightsForm


class PermissionChangeAdmin(admin.ModelAdmin):
    """Historique des changements de droits : consultation seule."""
    list_display = ['created_at', 'actor_label', 'kind', 'action', 'target_label', 'value', 'old_value', 'new_value']
    list_filter = ['kind', 'action']
    search_fields = ['actor_label', 'target_label', 'value']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class TemporaryGrantAdmin(admin.ModelAdmin):
    """Droits temporaires : consultation seule, même pour un superutilisateur (service accounts.rights)."""
    list_display = ['user', 'group', 'permission', 'starts_at', 'ends_at', 'reason', 'granted_by', 'revoked_at']
    list_filter = ['revoked_at']
    search_fields = ['user__username', 'reason']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(CustomUser, CustomUserAdmin)
admin.site.unregister(Group)
admin.site.register(Group, RightsGroupAdmin)
admin.site.register(PermissionChange, PermissionChangeAdmin)
admin.site.register(TemporaryGrant, TemporaryGrantAdmin)
