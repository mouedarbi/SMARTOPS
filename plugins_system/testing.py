"""
Fichier : testing.py
Projet : SMARTOPS (Core Application)
Module : plugins_system
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Outils de test des hooks : faux module enregistré dans le gestionnaire de plugins,
              actif ou non dans le registre, retiré à la fin du test.
"""

import pluggy

from licensing.models import Plugin

from .registry import plugin_manager

hookimpl = pluggy.HookimplMarker("smartops")


class FakeModuleMixin:
    """Pour TestCase : `register_module(objet, nom)` branche un faux module le temps du test."""

    def register_module(self, plugin, name='fake_module', active=True):
        plugin_manager.register(plugin, name=name)
        self.addCleanup(plugin_manager.unregister, name=name)
        Plugin.objects.create(slug=name.replace('_', '-'), name=name, python_path=name, is_active=active)
        return plugin
