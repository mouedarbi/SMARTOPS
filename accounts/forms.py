"""
Fichier : forms.py
Projet : SMARTOPS (Core Application)
Application : accounts
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Formulaires pour la gestion des utilisateurs, des rôles (groupes) et des droits
              temporaires. Les règles anti-escalade sont appliquées par les vues, via accounts.rights.
"""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, SetPasswordForm
from django.contrib.auth.models import Group, Permission
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .backends import NEVER_TEMPORARY
from .models import CustomUser
from .permissions import MANAGE_USER_PERMISSIONS, SUPERUSER_ONLY, has_any_access, has_permissions
from .rights import DEFAULT_GROUP_NAMES, password_lock_reason, rights_lock_reason
from .rights_display import (all_permissions, group_inherited, groups_by_permission, hidden_permission_ids,
                             permission_grid)

INPUT_CLASS = 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'

CHECKBOX_CLASS = 'h-5 w-5 text-blue-600 rounded border-slate-300 focus:ring-blue-500'


def _ids(values):
    """Identifiants saisis ou initiaux d'un champ à choix multiples, en entiers."""
    result = set()
    for value in values or ():
        value = getattr(value, 'pk', value)
        if str(value).isdigit():
            result.add(int(value))
    return result


class LoginForm(AuthenticationForm):
    """Connexion : refusée, sans ouvrir de session, à un compte qui n'a accès à aucun écran."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not has_any_access(user):
            raise forms.ValidationError(
                _("Votre compte n'a accès à aucun écran de SMARTOPS. Demandez à un administrateur de vérifier votre rôle."),
                code='no_access')


class CustomUserForm(forms.ModelForm):
    """
    Compte d'un utilisateur : identité, statuts. Groupes et permissions individuelles : seulement pour qui
    gère les droits (manage_user_permissions). Superutilisateur et équipe : seulement pour un superutilisateur actif.
    `actor` : l'utilisateur qui remplit le formulaire.
    """
    groups = forms.ModelMultipleChoiceField(queryset=Group.objects.order_by('name'), required=False,
                                            label=_("Groupes"))
    user_permissions = forms.ModelMultipleChoiceField(queryset=Permission.objects.all(), required=False,
                                                      label=_("Permissions individuelles"))

    class Meta:
        model = CustomUser
        fields = ['username', 'first_name', 'last_name', 'email', 'language', 'is_active', 'is_field_worker',
                  'is_superuser', 'is_staff']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'}),
            'first_name': forms.TextInput(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'}),
            'last_name': forms.TextInput(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'}),
            'email': forms.EmailInput(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'}),
            'language': forms.Select(attrs={'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 focus:ring-2 focus:ring-blue-500 shadow-sm'}),
            'is_active': forms.CheckboxInput(attrs={'class': CHECKBOX_CLASS}),
            'is_field_worker': forms.CheckboxInput(attrs={'class': CHECKBOX_CLASS}),
            'is_superuser': forms.CheckboxInput(attrs={'class': CHECKBOX_CLASS}),
            'is_staff': forms.CheckboxInput(attrs={'class': CHECKBOX_CLASS}),
        }

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        if not (actor.is_superuser and actor.is_active):
            del self.fields['is_superuser'], self.fields['is_staff']
        self.manages_rights = has_permissions(actor, (MANAGE_USER_PERMISSIONS,))
        if not self.manages_rights:
            del self.fields['groups'], self.fields['user_permissions']
        else:
            # Jamais une permission d'un module non chargé : ni proposée, ni acceptée ; celles détenues sont conservées.
            self.fields['user_permissions'].queryset = all_permissions()
            if self.instance.pk:
                self.initial.setdefault('groups', list(self.instance.groups.values_list('pk', flat=True)))
                self.initial.setdefault('user_permissions', list(all_permissions().filter(
                    pk__in=self.instance.user_permissions.all()).values_list('pk', flat=True)))
        # Ses propres droits, ou ceux d'un superutilisateur pour qui ne l'est pas : affichés en lecture seule
        # (un champ désactivé garde sa valeur actuelle, quoi qu'envoie le navigateur).
        self.rights_locked = rights_lock_reason(actor, self.instance)
        if self.rights_locked:
            for name in ('groups', 'user_permissions', 'is_active', 'is_superuser', 'is_staff'):
                if name in self.fields:
                    self.fields[name].disabled = True

        # L'e-mail reçoit le lien de réinitialisation du mot de passe : mêmes règles que le mot de passe.
        self.email_locked = bool(self.instance.pk and password_lock_reason(actor, self.instance))
        self.fields['email'].disabled = self.email_locked

    def ignored_rights(self):
        """Raison du verrou si des droits verrouillés ont été envoyés quand même (ils sont ignorés), sinon None."""
        if not self.rights_locked:
            return None
        for name in ('groups', 'user_permissions'):
            if name in self.fields and _ids(self.data.getlist(name)) - _ids(self.get_initial_for_field(self.fields[name], name)):
                return self.rights_locked
        for name in ('is_active', 'is_superuser', 'is_staff'):
            if name in self.fields and name in self.data and not self.get_initial_for_field(self.fields[name], name):
                return self.rights_locked
        return None

    def rights_values(self):
        """Arguments de accounts.rights.check_account_save / apply_account_rights, tirés des données validées."""
        data = self.cleaned_data
        flags = {name: data[name] for name in ('is_active', 'is_superuser', 'is_staff') if name in self.fields}
        return {
            'flags': flags,
            'groups': list(data['groups']) if 'groups' in self.fields else None,
            'permissions': (list(data['user_permissions']) + self.hidden_permissions()
                            if 'user_permissions' in self.fields else None),
        }

    def hidden_permissions(self):
        """Permissions détenues d'un module non chargé : absentes de la grille, conservées à l'enregistrement."""
        if not self.instance.pk:
            return []
        return list(Permission.objects.filter(pk__in=hidden_permission_ids(self.instance.user_permissions.all())))

    def group_choices(self):
        """Cases des groupes, cochées selon la saisie ou les groupes actuels."""
        selected = _ids(self['groups'].value())
        return [{'group': group, 'checked': group.pk in selected} for group in self.fields['groups'].queryset]

    def permission_modules(self):
        held = set(self.instance.user_permissions.values_list('pk', flat=True)) if self.instance.pk else set()
        return permission_grid(_ids(self['user_permissions'].value()), self.actor, held,
                               group_inherited(self.instance), groups_by_permission())

class CustomUserCreateForm(CustomUserForm):
    """
    Formulaire pour la création d'un utilisateur (avec mot de passe).
    """
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': INPUT_CLASS, 'autocomplete': 'new-password'}),
        label=_("Mot de passe"), strip=False
    )
    password_confirm = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': INPUT_CLASS, 'autocomplete': 'new-password'}),
        label=_("Confirmation"), strip=False
    )

    class Meta(CustomUserForm.Meta):
        fields = CustomUserForm.Meta.fields + ['password']

    def clean_password_confirm(self):
        confirmation = self.cleaned_data['password_confirm']
        if 'password' in self.cleaned_data and confirmation != self.cleaned_data['password']:
            raise forms.ValidationError(SetPasswordForm.error_messages['password_mismatch'], code='password_mismatch')
        return confirmation

    def save(self, commit=True):
        """Enregistre l'utilisateur avec son mot de passe haché."""
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    """
    « Mon profil » : l'utilisateur connecté modifie ses propres nom, prénom, e-mail et langue.
    L'identifiant, le rôle et l'état du compte restent gérés par un administrateur.
    """
    class Meta:
        model = CustomUser
        fields = ['first_name', 'last_name', 'email', 'language']
        widgets = {
            'language': forms.Select(attrs={'class': INPUT_CLASS}),
            'first_name': forms.TextInput(attrs={'class': INPUT_CLASS}),
            'last_name': forms.TextInput(attrs={'class': INPUT_CLASS}),
            'email': forms.EmailInput(attrs={'class': INPUT_CLASS}),
        }


class ProfilePasswordForm(PasswordChangeForm):
    """Changement de son propre mot de passe (ancien mot de passe exigé, règles de AUTH_PASSWORD_VALIDATORS)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = INPUT_CLASS


class UserPasswordForm(SetPasswordForm):
    """Nouveau mot de passe d'un autre utilisateur (règles de AUTH_PASSWORD_VALIDATORS, comme « Mon profil »)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = INPUT_CLASS


class GroupForm(forms.ModelForm):
    """Rôle (groupe) : nom et permissions. Le nom d'un rôle par défaut ne change pas (E2)."""
    permissions = forms.ModelMultipleChoiceField(queryset=Permission.objects.all(), required=False,
                                                 label=_("Permissions"))

    class Meta:
        model = Group
        fields = ['name']
        widgets = {'name': forms.TextInput(attrs={'class': INPUT_CLASS})}
        labels = {'name': _("Nom du rôle")}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.is_default = bool(self.instance.pk) and self.instance.name in DEFAULT_GROUP_NAMES
        if self.is_default:
            self.fields['name'].disabled = True
            self.fields['name'].help_text = _("Rôle par défaut : son nom ne peut pas être modifié.")
        self.fields['permissions'].queryset = all_permissions()  # jamais celles d'un module non chargé
        if self.instance.pk:
            self.initial.setdefault('permissions', list(self.instance.permissions.values_list('pk', flat=True)))

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if not self.is_default and name in DEFAULT_GROUP_NAMES:
            raise forms.ValidationError(_("Ce nom est réservé à un rôle par défaut."))
        return name

    def permission_modules(self):
        held = set(self.instance.permissions.values_list('pk', flat=True)) if self.instance.pk else set()
        return permission_grid(_ids(self['permissions'].value()), self.actor, held)

    def wanted_permissions(self):
        """Permissions saisies, plus celles d'un module non chargé déjà données au rôle (conservées)."""
        hidden = hidden_permission_ids(self.instance.permissions.all()) if self.instance.pk else []
        return list(self.cleaned_data['permissions']) + list(Permission.objects.filter(pk__in=hidden))


class TemporaryGrantForm(forms.Form):
    """Droit temporaire (D14) : un rôle OU une permission, pour une période ; jamais la gestion des droits."""
    group = forms.ModelChoiceField(queryset=Group.objects.none(), required=False, label=_("Rôle"),
                                   widget=forms.Select(attrs={'class': INPUT_CLASS}))
    permission = forms.ModelChoiceField(queryset=Permission.objects.none(), required=False, label=_("Permission"),
                                        widget=forms.Select(attrs={'class': INPUT_CLASS}))
    starts_at = forms.DateTimeField(required=False, label=_("Début (vide : maintenant)"),
                                    widget=forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': INPUT_CLASS},
                                                               format='%Y-%m-%dT%H:%M'))
    ends_at = forms.DateTimeField(label=_("Fin"),
                                  widget=forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': INPUT_CLASS},
                                                             format='%Y-%m-%dT%H:%M'))
    reason = forms.CharField(max_length=255, label=_("Motif"), widget=forms.TextInput(attrs={'class': INPUT_CLASS}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        never = Q()
        for code in NEVER_TEMPORARY | SUPERUSER_ONLY:
            app_label, codename = code.split('.')
            never |= Q(content_type__app_label=app_label, codename=codename)
        never_ids = Permission.objects.filter(never).values_list('pk', flat=True)
        self.fields['group'].queryset = Group.objects.exclude(permissions__in=never_ids).order_by('name')
        self.fields['permission'].queryset = (all_permissions().exclude(pk__in=never_ids)
                                              .order_by('content_type__app_label', 'codename'))
        self.fields['permission'].label_from_instance = lambda p: f'{p.content_type.app_label}.{p.codename}'

    def clean(self):
        data = super().clean()
        if bool(data.get('group')) == bool(data.get('permission')):
            raise forms.ValidationError(_("Choisissez soit un rôle, soit une permission."))
        starts_at = data.get('starts_at') or timezone.now()
        data['starts_at'] = starts_at
        if data.get('ends_at') and data['ends_at'] <= starts_at:
            self.add_error('ends_at', _("La fin doit être postérieure au début."))
        return data
