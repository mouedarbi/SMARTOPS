"""
Fichier : views.py
Projet : SMARTOPS (Core Application)
Application : licensing
Auteur : Mohamed Ouedarbi
Version : 1.2
Description : Vues pour l'activation des modules et la synchronisation avec le Portail, sous permissions Django.
"""

import json
import requests
import subprocess
import sys
import tempfile
import os
import signal
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils.translation import gettext as _
from django.conf import settings
from django.http import StreamingHttpResponse, JsonResponse

from .services import LicenseService
from .models import Plugin
from .installer import PluginInstaller
from system.models import SystemConfiguration
from accounts import permissions as perms
from accounts.permissions import require_permission


def _hot_reload(request):
    """
    Recharge l'application « à chaud » après l'ajout ou le retrait d'un module,
    pour prendre en compte le nouveau jeu d'apps (INSTALLED_APPS), de routes
    et de plugins Pluggy sans intervention manuelle.

    - Sous gunicorn : SIGHUP au process maître => reload gracieux des workers,
      sans coupure de service ni des requêtes en cours.
    - Sinon (runserver / autre) : redémarrage manuel requis pour les routes.

    Retourne une liste de lignes de log à afficher à l'utilisateur.
    """
    server = request.META.get('SERVER_SOFTWARE', '')

    if server.startswith('gunicorn'):
        try:
            os.kill(os.getppid(), signal.SIGHUP)
            return [
                ">>> Rechargement à chaud du serveur (gunicorn) déclenché.",
                ">>> Menu, routes et modules à jour dans quelques secondes — aucune action requise.",
            ]
        except Exception as exc:
            return [
                f">>> [Avertissement] Rechargement automatique impossible : {exc}",
                ">>> Redémarrez le service pour finaliser : sudo systemctl restart smartops-core",
            ]

    return [
        ">>> Le menu se met à jour immédiatement ; redémarrez le serveur pour recharger les routes du module.",
    ]


def _reload_application_stream(request):
    """Variante générateur de `_hot_reload`, pour les vues de streaming."""
    for line in _hot_reload(request):
        yield line + "\n"

@require_permission(GET=(perms.PLUGIN_VIEW,), POST=(perms.PLUGIN_VIEW, perms.LICENSE_ACTIVATE))
def plugin_list_view(request):
    """
    Affiche la liste des modules premium et gère le formulaire d'activation.
    """
    if request.method == 'POST':
        license_key = request.POST.get('license_key')
        if license_key:
            result = LicenseService.activate_plugin(license_key)
            if result.get('success'):
                messages.success(request, result.get('message'))
                _hot_reload(request)
            else:
                messages.error(request, result.get('error', _("Une erreur est survenue lors de l'activation.")))
        else:
            messages.warning(request, _("Veuillez saisir une clé de licence."))
        return redirect('plugin_list')

    plugins = list(Plugin.objects.all().order_by('-installed_at'))
    # Droplets proposés par chaque module actif, avec le choix de l'administrateur.
    from plugins_system.templatetags.module_hooks import droplets_by_module
    offered = {}
    for name, droplet in droplets_by_module(request):
        offered.setdefault(name, []).append(droplet)
    for plugin in plugins:
        plugin.droplets = [
            {'key': d['key'], 'title': d.get('title') or d['key'],
             'shown': bool((plugin.dashboard_droplets or {}).get(d['key'], d['default']))}
            for d in sorted(offered.get(plugin.python_path, []), key=lambda d: d.get('order', 100))
        ] if plugin.is_active else []
    context = {
        'plugins': plugins,
        'page_title': "Gestion des Modules Premium"
    }
    return render(request, 'licensing/plugin_list.html', context)

@require_permission(perms.PLUGIN_CHANGE, perms.PLUGIN_VIEW)
def plugin_dashboard_toggle_view(request, pk):
    """Affiche ou masque sur le tableau de bord du Core un module entier ou l'un de ses droplets (`droplet`, POST)."""
    if request.method != 'POST':
        return redirect('plugin_list')
    plugin = get_object_or_404(Plugin, pk=pk)
    show = request.POST.get('show') == '1'
    key = request.POST.get('droplet', '').strip()[:100]
    if key:
        # Un droplet du module : choix gardé même si le module est masqué.
        plugin.dashboard_droplets = {**(plugin.dashboard_droplets or {}), key: show}
        plugin.save(update_fields=['dashboard_droplets', 'updated_at'])
        from plugins_system.templatetags.module_hooks import droplets_by_module
        title = next((d.get('title') or key for name, d in droplets_by_module(request)
                      if name == plugin.python_path and d['key'] == key), key)
        if show:
            messages.success(request, _("Le droplet « %(title)s » de « %(name)s » est affiché sur le tableau de bord.") % {'title': title, 'name': plugin.name})
        else:
            messages.success(request, _("Le droplet « %(title)s » de « %(name)s » est masqué du tableau de bord.") % {'title': title, 'name': plugin.name})
        return redirect('plugin_list')
    plugin.show_on_dashboard = show
    plugin.save(update_fields=['show_on_dashboard', 'updated_at'])
    if plugin.show_on_dashboard:
        messages.success(request, _("Le droplet de « %(name)s » est affiché sur le tableau de bord.") % {'name': plugin.name})
    else:
        messages.success(request, _("Le droplet de « %(name)s » est masqué du tableau de bord.") % {'name': plugin.name})
    return redirect('plugin_list')

@require_permission(perms.MODULE_INSTALL, perms.LICENSE_ACTIVATE)
def plugin_install_stream_view(request):
    """
    Vue de streaming qui exécute l'installation et renvoie les logs en live. Elle valide et active la clé de
    licence, puis installe le module : elle exige les deux droits.
    """
    license_key = request.GET.get('license_key')
    if not license_key:
        return StreamingHttpResponse("Erreur : Clé de licence manquante.")

    def stream_installation():
        yield ">>> INITIALISATION DE L'INSTALLATION SECURISEE...\n"
        
        # 1. Validation
        yield ">>> Validation de la licence auprès du Portail SMARTOPS...\n"
        validation_data = LicenseService.validate_key_with_portal(license_key)
        
        if not validation_data.get('success'):
            yield f"!!! ERREUR VALIDATION : {validation_data.get('error')}\n"
            return

        plugin_slug = validation_data['plugin_slug']
        yield f">>> Licence validée pour : {validation_data['plugin_name']} (v{validation_data['version']})\n"

        # Contrôle local : un module déjà actif garde sa licence actuelle
        if Plugin.objects.filter(slug=plugin_slug, is_active=True).exists():
            yield (
                f"!!! ERREUR : le module '{validation_data['plugin_name']}' est déjà installé et actif. "
                "Désinstallez-le avant d'utiliser une autre licence.\n"
            )
            return

        # 2. Préparation base de données locale
        yield ">>> Mise à jour du registre local des modules...\n"
        plugin, created = Plugin.objects.get_or_create(slug=plugin_slug)
        plugin.name = validation_data['plugin_name']
        plugin.version = validation_data['version']
        plugin.python_path = validation_data.get('package_name', plugin_slug.replace('-', '_'))
        plugin.license_key = license_key
        plugin.is_active = True
        plugin.save()

        # 3. Installation physique
        yield f">>> Téléchargement et installation de {plugin.python_path} via PIP...\n"
        
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                package_file = os.path.join(temp_dir, "package.tar.gz")
                resp = requests.get(validation_data['download_url'], stream=True)
                with open(package_file, 'wb') as f:
                    for chunk in resp.iter_content(chunk_size=8192):
                        f.write(chunk)
                
                process = subprocess.Popen(
                    [sys.executable, "-m", "pip", "install", "--upgrade", package_file],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                )
                for line in process.stdout:
                    yield f"    {line}"
                process.wait()
                
                if process.returncode != 0:
                    yield f"!!! ERREUR PIP (Code {process.returncode})\n"
                    plugin.is_active = False
                    plugin.save()
                    return

            # Modules requis (SMARTOPS_REQUIRES) : sans eux, on retire le paquet et on s'arrête.
            missing = PluginInstaller.missing_requirements(plugin.python_path)
            if missing:
                yield f"!!! ERREUR : {PluginInstaller.missing_message(missing)}\n"
                subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y",
                                *PluginInstaller.distribution_names(plugin.python_path)], capture_output=True, text=True)
                plugin.is_active = False
                plugin.save()
                return

            # 4. Migrations, dans un nouveau processus qui connaît le module (voir PluginInstaller.migrate_command)
            yield ">>> Lancement des migrations de base de données...\n"
            process = subprocess.Popen(
                PluginInstaller.migrate_command(), cwd=settings.BASE_DIR,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
            )
            for line in process.stdout:
                yield f"    {line}"
            process.wait()
            if process.returncode != 0:
                yield f"!!! ERREUR MIGRATIONS (Code {process.returncode})\n"
                plugin.is_active = False
                plugin.save()
                return
            yield "\n🎉 MODULE ACTIVÉ ET INSTALLÉ AVEC SUCCÈS !\n"
            yield from _reload_application_stream(request)

        except Exception as e:
            yield f"!!! ERREUR FATALE : {str(e)}\n"
            plugin.is_active = False
            plugin.save()

    return StreamingHttpResponse(stream_installation(), content_type='text/plain')

@require_permission(perms.MODULE_UNINSTALL)
def plugin_uninstall_stream_view(request):
    """
    Vue de streaming pour la désinstallation physique d'un module.
    """
    slug = request.GET.get('slug')
    plugin = get_object_or_404(Plugin, slug=slug)
    
    def stream_uninstallation():
        yield f">>> DESINSTALLATION DU MODULE : {plugin.name}...\n"

        # 0. Un module actif qui dépend de celui-ci empêche sa désinstallation (avant toute libération de licence).
        dependents = PluginInstaller.dependents(plugin.python_path or plugin.slug.replace('-', '_'))
        if dependents:
            yield ("!!! ERREUR : désinstallez d'abord le ou les modules qui en dépendent : "
                   f"{', '.join(dependent.name for dependent in dependents)}.\n")
            return

        
        # 1. Libération de la licence sur le Portail
        yield ">>> Communication avec le Portail pour libérer la licence...\n"
        sys_config = SystemConfiguration.get_instance()
        marketplace_url = settings.MARKETPLACE_URL
        
        try:
            resp = requests.post(f"{marketplace_url}/api/licensing/release/", json={
                "installation_uuid": str(sys_config.installation_uuid),
                "license_key": plugin.license_key
            }, timeout=10)
            
            if resp.status_code == 200:
                yield ">>> Licence libérée sur le Portail avec succès.\n"
            else:
                yield f">>> [Avertissement] Le Portail a refusé la libération ({resp.status_code}).\n"
        except Exception as e:
            yield f">>> [Erreur] Échec de connexion : {str(e)}\n"

        # 2. Désactivation et Suppression PIP
        yield ">>> Désactivation dans le registre local...\n"
        package_name = plugin.python_path or plugin.slug.replace('-', '_')
        # pip désinstalle par nom de paquet (pyproject.toml), pas par nom de module Python.
        distributions = PluginInstaller.distribution_names(package_name)

        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "pip", "uninstall", "-y", *distributions],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
            )
            for line in process.stdout:
                yield f"    {line}"
            process.wait()

            if process.returncode != 0:
                yield f"!!! ERREUR PIP (Code {process.returncode}) : le paquet {', '.join(distributions)} n'a pas pu être désinstallé.\n"
                return

            yield ">>> Nettoyage de la base de données...\n"
            plugin.delete()
            yield "\n✅ MODULE DESINSTALLE AVEC SUCCÈS !\n"
            yield ">>> La licence a été libérée sur le Portail.\n"
            yield from _reload_application_stream(request)

        except Exception as e:
            yield f"!!! ERREUR LORS DE LA SUPPRESSION : {str(e)}\n"

    return StreamingHttpResponse(stream_uninstallation(), content_type='text/plain')

@require_permission(perms.PORTAL_SYNC)
def api_check_sync(request):
    """
    API interne appelée par le dashboard pour synchroniser en arrière-plan.
    Gère un throttle de 24h pour éviter de surcharger le portail.
    """
    from django.utils import timezone
    from datetime import timedelta
    
    config = SystemConfiguration.get_instance()
    force = request.GET.get('force') == 'true'
    
    # Si la dernière synchro date de moins de 24h, on ignore (sauf si force=true)
    if not force and config.last_sync_portal:
        if timezone.now() < config.last_sync_portal + timedelta(hours=24):
            return JsonResponse({
                "success": True, 
                "message": "Synchro récente, sautée.",
                "already_synced": True
            })
    
    result = LicenseService.sync_with_portal()
    return JsonResponse(result)

@require_permission(perms.PORTAL_SYNC, perms.DASHBOARD_VIEW)
def sync_portal_view(request):
    """
    Déclenche la synchronisation manuelle avec le Portail SMARTOPS, puis ramène au tableau de bord.
    """
    result = LicenseService.sync_with_portal()
    if result.get('success'):
        if result.get('updates_available'):
            messages.warning(request, _("Synchronisation réussie. %(count)s mise(s) à jour disponible(s) !") % {'count': len(result['module_updates'])})
        else:
            messages.success(request, _("Votre système est à jour."))
    else:
        messages.error(request, _("Échec de la synchronisation : %(error)s") % {'error': result.get('error')})
    return redirect('dashboard')
