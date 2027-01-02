# SMARTOPS — Plateforme de Maintenance Technique (GMAO)

![Version](https://img.shields.io/badge/version-1.1.0--beta-orange)
![Python](https://img.shields.io/badge/python-3.13%2B-blue)
![Django](https://img.shields.io/badge/django-6.0%2B-green)
![Status](https://img.shields.io/badge/status-beta-yellow)
![License](https://img.shields.io/badge/license-MIT-green)

SMARTOPS est une solution de gestion de maintenance (GMAO) de niveau entreprise, conçue pour être transversale, hautement configurable et auto-hébergeable. Elle permet aux entreprises de piloter l'ensemble de leur cycle de vie technique, de l'inventaire des équipements jusqu'à la traçabilité des interventions.

---

## Version Beta — v1.1.0

> **Cette version est une release Beta.** Le cœur métier (Auth, Inventaire, Maintenance, Planning, API REST) est opérationnel et en cours de mise en production. Certaines fonctionnalités avancées restent en cours de développement (voir Roadmap).

### Fonctionnalités disponibles dans cette version

| Module | Fonctionnalité | Statut |
|---|---|---|
| **Authentification** | Connexion / Déconnexion | ✅ Opérationnel |
| **Comptes** | Gestion des utilisateurs (création, édition, suppression logique) | ✅ Opérationnel |
| **Comptes** | Rôles éditables (groupes Django) et permissions par utilisateur — voir « Rôles et permissions » | ✅ Opérationnel |
| **Inventaire** | Gestion des Clients B2B | ✅ Opérationnel |
| **Inventaire** | Gestion des Lieux par client | ✅ Opérationnel |
| **Inventaire** | Gestion des Équipements avec champs personnalisés (JSON) | ✅ Opérationnel |
| **Inventaire** | Génération de QR Code par équipement + impression d'étiquettes (unitaire / planche A4) | ✅ Opérationnel |
| **Inventaire** | Certificat de visite technique (PDF) + consultation publique via scan QR Code | ✅ Opérationnel |
| **Maintenance** | Création et suivi des tickets d'intervention | ✅ Opérationnel |
| **Maintenance** | Workflow complet : Ouvert → En cours → Résolu → Clôturé | ✅ Opérationnel |
| **Maintenance** | Détail d'intervention par onglets : Rapport/clôture, Photos, Historique | ✅ Opérationnel |
| **Planning** | Calendrier des interventions (FullCalendar) | ✅ Opérationnel |
| **Planning** | Récurrences automatiques (hebdo, mensuel, trimestriel) | 🔜 v0.3.0 |
| **Technicien** | Interface mobile-first pour les techniciens terrain | ✅ Opérationnel |
| **Licensing** | Système de plugins avec Hardware Binding (UUID machine) | ✅ Opérationnel |
| **Licensing** | Rechargement à chaud des modules premium | ✅ Opérationnel |
| **REST API** | Endpoints DRF (JWT) pour application mobile | ✅ Opérationnel |
| **API Docs** | Documentation Swagger / OpenAPI (drf-spectacular) | ✅ Opérationnel |

### Limitations connues (Beta)

- Pas d'inscription publique — les comptes sont créés par l'administrateur (système B2B)
- Les récurrences automatiques de planning ne sont pas encore disponibles (voir Roadmap)
- Le portail Marketplace est un service séparé (SMARTOPS Portal)

---

## Architecture Système

SMARTOPS repose sur une architecture **hybride** :

- **Application Core (Auto-hébergée)** : Le moteur métier fonctionne en local sur le serveur du client, garantissant une souveraineté totale sur les données (RGPD).
- **Portail Marketplace (Cloud)** : Un portail centralisé gère le cycle de vie des licences, l'activation des modules Premium et les mises à jour, via une authentification sécurisée par `Hardware Binding` (UUID unique par machine).

## Modules et Fonctionnalités

- **Gestion du Patrimoine** : Inventaire dynamique des Clients, Lieux et Équipements avec champs personnalisés (JSON), génération de QR Code et impression d'étiquettes.
- **Maintenance Avancée** : Workflow complet de tickets (Priorités, Types, État), détail d'intervention par onglets (Rapport/clôture, Photos, Historique) et traçabilité des interventions.
- **Planning** : Calendrier des interventions avec intégration FullCalendar. Récurrences prévues en v0.3.0.
- **Interface Technicien** : Dashboard mobile-first avec vue journalière/hebdomadaire et intégration maps.
- **API REST & Documentation** : API DRF sécurisée par JWT pour l'application mobile, avec documentation Swagger/Redoc auto-générée (drf-spectacular).
- **Moteur de Plugins** : Système `Pluggy` permettant d'injecter de la logique métier sans modifier le cœur du système, avec rechargement à chaud des modules Premium.
- **Licensing Intelligent** : Verrouillage par UUID machine pour la protection de la propriété intellectuelle.

---

## Prérequis Techniques

- **Runtime** : Python 3.13+, Django 6.0+
- **Base de données** : MySQL 8.0+
- **Environnement** : Virtualenv

## Installation

### 1. Cloner le dépôt

```bash
git clone https://github.com/mouedarbi/SMARTOPS.git
cd SMARTOPS
```

### 2. Mise en place de l'environnement

Linux / macOS :

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell) :

```powershell
py -3.13 -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> Si PowerShell refuse d'exécuter `Activate.ps1`, autorisez les scripts locaux pour votre utilisateur :
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 3. Création de la base de données

SMARTOPS ne crée pas la base lui-même : créez une base vide et un utilisateur dédié avant la première migration. Connectez-vous à MySQL avec un compte administrateur (`mysql -u root -p`), puis :

```sql
CREATE DATABASE smartops_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'smartops'@'localhost' IDENTIFIED BY 'choisissez-un-mot-de-passe';
GRANT ALL PRIVILEGES ON smartops_db.* TO 'smartops'@'localhost';
```

### 4. Configuration

Créez un fichier `.env` à la racine (voir `.env.example`) :

```ini
SECRET_KEY=your-secret-key
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost
DATABASE_URL=mysql://smartops:choisissez-un-mot-de-passe@localhost:3306/smartops_db
MARKETPLACE_URL=https://www.opensmartops.org
```

Remplacez `SECRET_KEY` par une valeur longue et aléatoire, par exemple celle que génère :
`python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`

### 5. Initialisation

```bash
python manage.py migrate           # crée aussi la table du cache
python manage.py createsuperuser   # rôle Administrateur ; tous les droits en tant que superutilisateur
python manage.py runserver 0.0.0.0:8000
```

---

## Rôles et permissions

Tout accès est contrôlé par les **permissions Django** : écrans web, interface terrain, API REST, menus et boutons.
Un **rôle** est un **groupe Django** ; il se crée et se modifie dans *Paramètres → Rôles*.

### Rôles fournis

| Rôle | Ce qu'il donne |
|---|---|
| **Administrateur** | Tout le Gestionnaire, plus les comptes, les droits, les rôles, l'historique, les modules et licences, la disposition du tableau de bord et l'interface terrain |
| **Gestionnaire** | Tableau de bord, configuration, référentiel (clients, lieux, équipements, types), interventions (création, assignation, clôture), techniciens, photos |
| **Technicien** | Interface terrain seulement |

Les trois rôles fournis gardent leur nom (ni renommés, ni supprimés) ; leurs permissions restent modifiables.
La suppression définitive d'une intervention n'est donnée à aucun rôle : elle est réservée au superutilisateur.

### Principes

- **Permissions** : celles que Django crée pour chaque modèle (consulter, ajouter, modifier, supprimer) et des
  permissions métier (`assign_ticket`, `close_ticket`, `access_technician_portal`, `view_dashboard`,
  `install_module`, `manage_user_permissions`, `manage_groups`…). Toutes sont déclarées dans
  `accounts/permissions.py`, seul endroit où elles sont écrites en toutes lettres. Les grilles ne proposent que
  celles-ci et celles des modules ; un droit qu'on ne possède pas y est grisé. La suppression définitive d'une
  intervention est réservée au superutilisateur : elle ne s'accorde pas.
- **Un écran exige aussi la lecture de ce qu'il affiche** (par exemple, créer une intervention exige de pouvoir
  consulter clients, lieux, équipements et techniciens). Sans le droit : page 403 ; sans connexion : page de
  connexion.
- **Intervenant terrain** : une case du compte, indépendante des droits. Elle crée le profil Technicien (planning,
  assignation). L'interface terrain exige cette case **et** la permission `access_technician_portal`.
- **Droits temporaires** : un rôle ou une permission accordé pour une période (début, fin, motif), sans tâche
  planifiée ; révocable à tout moment. La gestion des droits ne s'accorde jamais temporairement.
- **Fiche utilisateur** : droits effectifs regroupés par module, chacun avec son origine (individuel, via un rôle,
  temporaire), droits temporaires et historique de tous les changements de droits (qui, quand, quoi).

### Journal d'activité

**Paramètres → Journal d'activité** montre qui a fait quoi, du plus récent au plus ancien, avec des filtres par auteur,
action, période et nom de l'élément. Il s'appuie sur [django-auditlog](https://github.com/jazzband/django-auditlog).

- **Noté** : créations, modifications (ancienne et nouvelle valeur) et suppressions des données, des comptes, des rôles,
  de la configuration et des modules ; droits ajoutés ou retirés ; mots de passe changés ; connexions, échecs et
  déconnexions, avec l'adresse IP. Le nom d'un élément reste lisible après sa suppression.
- **Jamais noté** : le contenu des mots de passe, clés et secrets, et la position GPS des techniciens.
- **Accès** : permission `activity.view_activityentry`, donnée au rôle Administrateur. Elle montre l'activité de toute
  l'application, y compris des données que la personne ne peut pas ouvrir par ailleurs.
- **Lecture seule** : aucun écran ne modifie ni n'efface une ligne. Pour limiter la durée de conservation (RGPD), la
  commande `python manage.py auditlogflush --before-date AAAA-MM-JJ` efface les lignes plus anciennes.

### Règles anti-escalade

1. Seul un superutilisateur accorde ou retire les statuts superutilisateur et équipe.
2. Personne ne modifie ses propres droits, ni un rôle dont il est membre (sauf le superutilisateur).
3. On n'accorde que ce que l'on possède soi-même de façon permanente.
4. Le dernier superutilisateur actif ne peut être ni rétrogradé ni désactivé.
5. Toute modification de droits est tracée, y compris depuis l'administration Django.

### Application mobile

Le jeton JWT et `/api/v1/auth/me/` fournissent toujours un champ `role` (`admin`, `manager` ou `technician`),
calculé à partir des rôles : Administrateur → `admin`, sinon Gestionnaire → `manager`, sinon `technician`.
Un droit temporaire ne le change pas. Ce champ n'autorise rien : l'API applique les mêmes permissions que le web.

### Modules

Les permissions d'un module sont créées par ses migrations et apparaissent dans les grilles, regroupées par module.
Une entrée de menu d'un module peut exiger une permission (clé `permission` de `register_menu_items`).

---

## Subtilités Architecturales

- **Hardware Binding** : Le système génère un UUID unique au premier lancement (`SystemConfiguration`). Il est immuable et obligatoire pour toute communication avec le portail Marketplace.
- **Sync Silencieuse** : Le dashboard interroge le portail via une API non-bloquante avec un throttle de 24h pour vérifier les mises à jour.
- **Auto-Installation** : Le système télécharge les archives des modules Premium, les installe dans le virtualenv et exécute les migrations automatiquement.
- **Routage Dynamique** : Les modules hot-plug sont détectés et routés automatiquement via `INSTALLED_APPS`.

---

## Roadmap

| Version | Contenu | Statut |
|---|---|---|
| `v0.1.0-alpha` | MVP — Authentification, Inventaire, Maintenance, Planning, Technicien | ✅ Publiée |
| `v0.2.0-beta` | REST API (DRF) + Documentation Swagger/OpenAPI, QR Codes, onglets d'intervention, rechargement à chaud des modules | ✅ Publiée |
| `v1.1.0` | Permissions Django et rôles éditables, interface FR/NL/EN, planning par technicien, tableau de bord sur mesure, modules (hooks, droplets) | ✅ Publiée |
| Prochaines versions | Récurrences de planning, notifications temps réel, release stable production-ready | 🔜 |

---

## Changelog

### v1.1.0
- Tous les accès (écrans web, interface terrain, API REST, menus et boutons) sont contrôlés par les permissions
  Django ; les rôles sont des groupes éditables (*Paramètres → Rôles*).
- Écrans des utilisateurs et des rôles : droits effectifs par module avec leur origine, droits temporaires,
  historique des changements de droits ; statut « Intervenant terrain » indépendant des droits.
- Application mobile : le champ `role` du jeton JWT et de `/api/v1/auth/me/` est conservé, calculé à partir des
  groupes.
- Interface en français, néerlandais et anglais, au choix de chaque utilisateur.
- Planning par technicien, interventions d'équipe, types d'intervention configurables, annulation, réassignation
  et ticket de suite ; liste des interventions en onglets avec tri, filtres et pagination.
- Interface terrain : interventions en retard, fiche de l'appareil, itinéraire, géolocalisation au démarrage.
- Leads et prospects, numéro client, archivage des clients, lieux et appareils.
- Tableau de bord sur mesure (droplets des modules), menu repliable, notifications, fonctionnement sans Internet.
- Modules : hooks des tickets, blocs de fiche, champs de formulaire, données dans l'API, dépendances ; guide de
  développement ; enregistrement de l'installation auprès du Portail.
- Journal d'activité : qui a créé, modifié ou supprimé quoi, droits, mots de passe changés, connexions.
- Limitation des tentatives de connexion ; `SECRET_KEY` fournie uniquement par l'environnement.

**Changements pour les modules** (incompatibles avec le code qui s'appuyait sur le rôle) :

- `role` n'est plus une colonne de l'utilisateur : `CustomUser.objects.filter(role=...)` et `user.role = ...` ne
  fonctionnent plus. La lecture de `user.role` (et `get_role_display()`) reste possible : valeur calculée à partir
  des groupes (Administrateur → `admin`, sinon Gestionnaire → `manager`, sinon `technician`), pour l'application
  mobile. Elle **n'autorise rien** : ne l'utilisez pas pour un contrôle d'accès.
- `user.is_admin`, `user.is_manager` et `user.is_technician` sont supprimés.
- Vérifier les droits à la place :
  - vue web : `@require_permission('app_label.codename', ...)` (toutes exigées ; `login_only` pour une vue
    ouverte à tout compte connecté) — `accounts.permissions` ;
  - dans le code : `has_permissions(user, ('app_label.codename', ...))` (compte actif et non supprimé) ou
    `user.has_perm('app_label.codename')` ;
  - interface terrain : `has_technician_portal(user)` (permission `maintenance.access_technician_portal` et statut
    `is_field_worker`) ;
  - menus : clé `permission` des entrées renvoyées par `register_menu_items` (une permission ou une liste, toutes
    exigées) ;
  - gabarits : `{% if perms.app_label.codename %}`.
- Les permissions propres à un module se déclarent dans ses modèles (`Meta.permissions`) et sont créées par ses
  migrations ; elles apparaissent alors dans les grilles de droits.

### v0.2.0-beta — 2026-09-10
- Migration de la base de données vers MySQL
- API REST (DRF) sécurisée par JWT + documentation Swagger/Redoc (drf-spectacular)
- Génération de QR Code vectoriel par équipement + impression d'étiquettes (unitaire / planche A4)
- Certificat de visite technique au format procès-verbal (PDF) + consultation publique via scan QR Code
- Détail d'intervention par onglets : Rapport/clôture terrain, Photos (galerie + upload), Historique
- Rechargement à chaud des modules premium (licensing)
- Renommage "Bâtiment" → "Lieu" dans toute l'interface
- Réorganisation du menu latéral et suppression du rôle résiduel "consultant"

### v0.1.0-alpha — 2026-06-10
- Authentification complète (login/logout, rôles)
- Gestion des utilisateurs avec suppression logique
- Inventaire : Clients, Bâtiments, Équipements avec champs dynamiques
- Tickets de maintenance avec workflow complet
- Calendrier des interventions (FullCalendar)
- Interface technicien mobile-first (dashboard journalier/hebdomadaire)
- Système de licensing avec Hardware Binding
- Moteur de plugins hot-plug
- CI/CD via GitHub Actions

---

## Contribuer

Les contributions sont les bienvenues : lisez le [guide de contribution](CONTRIBUTING.md) et le
[code de conduite](CODE_OF_CONDUCT.md). Pour développer un module : [Développer un module](docs/developper-un-module.md).

Une faille de sécurité ? Ne créez pas d'issue publique : suivez la [politique de sécurité](SECURITY.md).

---

## Licence

MIT — SMARTOPS © 2026 — Mohamed Ouedarbi
