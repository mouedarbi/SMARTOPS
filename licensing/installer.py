"""
Fichier : installer.py
Projet : SMARTOPS (Core Application)
Application : licensing
Auteur : Mohamed Ouedarbi
Version : 1.1
Description : Moteur universel d'installation de modules premium. 
              Gère le téléchargement sécurisé, l'installation pip et les migrations.
              Inspiré de la logique validée dans le POC.
"""

import importlib
import json
import subprocess
import sys
import logging
from importlib.metadata import packages_distributions
import os
import requests
import tempfile
from django.conf import settings

logger = logging.getLogger(__name__)

# Lit SMARTOPS_REQUIRES dans le __init__.py d'un paquet de module (nouveau processus : le paquet vient
# d'être installé par pip et le processus en cours ne le connaît pas forcément).
READ_REQUIREMENTS = (
    "import importlib, json, sys\n"
    "module = importlib.import_module(sys.argv[1])\n"
    "print(json.dumps(list(getattr(module, 'SMARTOPS_REQUIRES', []))))"
)

class PluginInstaller:
    """
    Service responsable de l'installation physique des paquets de modules (Hot-Plug).
    """

    @staticmethod
    def distribution_names(package_name):
        """
        Nom(s) pip du paquet qui fournit le module Python `package_name`.
        Ex. : contrats_de_maintenance -> smartops-plugin-contrats-de-maintenance
        (nom défini dans le pyproject.toml de l'archive, différent du nom d'import).
        """
        importlib.invalidate_caches()
        return sorted(set(packages_distributions().get(package_name, []))) or [package_name]

    @staticmethod
    def install(package_name, download_url):
        """
        Télécharge le module depuis le Portail et l'installe via pip.
        """
        logger.info(f"Début de l'installation physique de {package_name}...")
        
        try:
            # 1. Téléchargement sécurisé dans un répertoire temporaire
            with tempfile.TemporaryDirectory() as temp_dir:
                package_file = os.path.join(temp_dir, f"{package_name}.tar.gz")
                
                logger.info(f"Téléchargement du package depuis : {download_url}")
                response = requests.get(download_url, stream=True, timeout=60)
                response.raise_for_status()
                
                with open(package_file, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                
                logger.info("Téléchargement réussi. Lancement de pip install...")
                
                # 2. Installation pip dans le venv actuel
                pip_command = [sys.executable, "-m", "pip", "install", package_file]
                result = subprocess.run(pip_command, capture_output=True, text=True, check=True)
                
                logger.info(f"Pip output : {result.stdout}")

            # 3. Modules requis : sans eux, le paquet est retiré et l'installation refusée.
            missing = PluginInstaller.missing_requirements(package_name)
            if missing:
                subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y",
                                *PluginInstaller.distribution_names(package_name)], capture_output=True, text=True)
                return False, PluginInstaller.missing_message(missing)

            # 3. Lancement des migrations Django (dont celles du module)
            migrated, output = PluginInstaller.run_migrations()
            if not migrated:
                return False, f"Erreur lors des migrations : {output}"

            return True, f"Installation de {package_name} terminée avec succès."

        except subprocess.CalledProcessError as e:
            logger.error(f"Erreur PIP : {e.stderr}")
            return False, f"Erreur lors de l'installation pip : {e.stderr}"
        except Exception as e:
            logger.exception("Erreur inattendue lors de l'installation.")
            return False, str(e)

    @staticmethod
    def migrate_command():
        """
        Commande `manage.py migrate` lancée dans un nouveau processus. Le processus en cours a calculé
        INSTALLED_APPS à son démarrage, avant l'activation du module : il ne connaît pas les migrations
        du module. Un nouveau processus relit les modules actifs en base (settings.get_dynamic_apps).
        """
        return [sys.executable, str(settings.BASE_DIR / 'manage.py'), 'migrate', '--noinput']

    @staticmethod
    def run_migrations():
        """
        Applique les migrations du Core et des modules actifs. Le module doit déjà être actif en base.
        Retourne (succès, sortie de la commande).
        """
        logger.info("Exécution des migrations Django...")
        result = subprocess.run(PluginInstaller.migrate_command(), capture_output=True, text=True,
                                cwd=settings.BASE_DIR)
        output = (result.stdout + result.stderr).strip()
        if result.returncode != 0:
            logger.error(f"Erreur lors des migrations : {output}")
            return False, output
        logger.info("Migrations terminées.")
        return True, output

    @staticmethod
    def missing_message(missing):
        """Message d'un module requis absent (noms de paquets : chantiers, ...)."""
        return f"Ce module a besoin du ou des modules suivants, à installer d'abord : {', '.join(missing)}."

    @staticmethod
    def requirements(package_name):
        """
        Paquets des modules dont `package_name` a besoin (SMARTOPS_REQUIRES de son __init__.py),
        ou None si le paquet est illisible (absent, ou erreur à l'import).
        """
        try:
            result = subprocess.run([sys.executable, '-c', READ_REQUIREMENTS, package_name],
                                    capture_output=True, text=True, timeout=60, cwd=settings.BASE_DIR)
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        try:
            return [str(name) for name in json.loads(result.stdout.strip().splitlines()[-1])]
        except (ValueError, IndexError):
            return None

    @staticmethod
    def missing_requirements(package_name):
        """Modules requis par `package_name` qui ne sont pas installés et actifs (noms de paquets)."""
        from .models import Plugin
        required = PluginInstaller.requirements(package_name) or []
        active = set(Plugin.objects.filter(is_active=True).values_list('python_path', flat=True))
        return [name for name in required if name not in active]

    @staticmethod
    def dependents(package_name):
        """Modules actifs qui ont besoin de `package_name` (ils empêchent sa désinstallation)."""
        from .models import Plugin
        return [plugin for plugin in Plugin.objects.filter(is_active=True).exclude(python_path=package_name)
                if package_name in (PluginInstaller.requirements(plugin.python_path) or [])]
