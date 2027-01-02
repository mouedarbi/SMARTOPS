"""
Fichier : admin.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.2
Description : Administration Django des utilisateurs (intervenant terrain, suppression logique), des groupes et de
              l'historique des changements de droits. Les formulaires d'utilisateur et de groupe appliquent les
              règles anti-escalade du service accounts.rights ; l'historique est en lecture seule.
"""

from django import forms
from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.contrib.auth.models import Group

from accounts import rights

from .models import CustomUser, PermissionChange, TemporaryGrant


class ActorFormMixin:
    """Donne au formulaire l'utilisateur qui l'envoie (attribut `actor`), pour les contrôles de accounts.rights."""

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        return type(form.__name__, (form,), {'actor': request.user})


class UserRightsFormMixin:
    """Applique accounts.rights.check_user_change aux groupes, permissions et drapeaux saisis."""

    actor = None

    def clean(self):
        cleaned = super().clean()
        user = self.instance
        current = CustomUser.objects.get(pk=user.pk) if user.pk else None
        old_groups = set(current.groups.all()) if current else set()
        old_permissions = set(current.user_permissions.all()) if current else set()
        new_groups = set(cleaned.get('groups', old_groups) or ())
        new_permissions = set(cleaned.get('user_permissions', old_permissions) or ())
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

    def clean_email(self):
        """L'e-mail reçoit le lien de réinitialisation du mot de passe : mêmes règles que le mot de passe."""
        email = self.cleaned_data['email']
        if 'email' in self.changed_data:
            reason = rights.password_lock_reason(self.actor, self.instance)
            if reason:
                raise forms.ValidationError(reason)
        return email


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
    """Administration des utilisateurs : ajoute l'intervenant terrain, la langue et la suppression logique."""
    model = CustomUser
    form = RightsUserChangeForm
    add_form = RightsUserCreationForm
    list_display = ['username', 'email', 'is_field_worker', 'is_staff', 'is_deleted']
    list_filter = UserAdmin.list_filter + ('is_field_worker',)
    fieldsets = UserAdmin.fieldsets + (
        ('Informations Métier', {'fields': ('is_field_worker', 'language', 'is_deleted', 'deleted_at')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Informations Métier', {'fields': ('is_field_worker',)}),
    )
    # Suppression logique uniquement, depuis l'application (contrôle des interventions ouvertes) :
    # une suppression définitive retirerait le technicien de son historique d'interventions.
    readonly_fields = ('is_deleted', 'deleted_at')

    def has_delete_permission(self, request, obj=None):
        """Pas de suppression définitive d'un compte."""
        return False

    def has_change_permission(self, request, obj=None):
        """Écran du mot de passe : mêmes règles que celui de l'application (accounts.rights.password_lock_reason)."""
        match = request.resolver_match
        if (obj is not None and match is not None and match.url_name == 'auth_user_password_change'
                and rights.password_lock_reason(request.user, obj)):
            return False
        return super().has_change_permission(request, obj)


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

# Connexions (django-axes) : la navigation par date échoue sous MySQL sans les tables de fuseaux horaires, absentes
# par défaut. Les filtres par date restent disponibles.
for axes_model in (AccessAttempt, AccessFailureLog, AccessLog):
    admin.site.get_model_admin(axes_model).date_hierarchy = None
