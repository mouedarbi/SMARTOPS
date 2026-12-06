"""
Fichier : forms.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Formulaires du Core extensibles par les modules (hooks extend_form et form_saved).
"""

from .hooks import call_hook


class ModuleFormMixin:
    """
    À placer avant forms.ModelForm. Les modules actifs ajoutent leurs champs (hook extend_form) ;
    `module_fields` les liste pour l'affichage. Après l'enregistrement, `save_module_fields(instance)`
    leur transmet l'objet (hook form_saved) : appelé par save(commit=True), ou par la vue qui
    enregistre elle-même l'objet après save(commit=False).
    """
    module_form_name = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        core_fields = set(self.fields)
        call_hook('extend_form', form_name=self.module_form_name, form=self)
        self.module_field_names = [name for name in self.fields if name not in core_fields]

    @property
    def module_fields(self):
        return [self[name] for name in self.module_field_names]

    def save(self, commit=True):
        instance = super().save(commit=commit)
        if commit:
            self.save_module_fields(instance)
        return instance

    def save_module_fields(self, instance):
        call_hook('form_saved', form_name=self.module_form_name, form=self, instance=instance)
