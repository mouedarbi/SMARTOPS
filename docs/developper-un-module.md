# Développer un module SMARTOPS

Chaque module a son propre dépôt, `SMARTOPS_MODULE_<SLUG>` (ex. `SMARTOPS_MODULE_CONTRATS`), avec à la racine :

```
module.json          manifeste : identité, version, compatibilité, menu, modules requis
pyproject.toml       paquet pip (smartops-plugin-<slug>) + point d'entrée pluggy (groupe smartops.plugins)
<paquet>/            code Python (le slug avec des « _ »), gabarits, migrations
tools/build_archive.py   construit dist/<paquet>-<version>.tar.gz (archive publiée sur le Portal)
tools/run_tests.sh       tests dans le Core, base en mémoire
```

Les dépôts des modules requis sont clonés à côté (`../SMARTOPS_MODULE_<SLUG>`), le Core dans `../SMARTOPS`.
`tools/run_tests.sh` ajoute d'office les modules requis ; on peut en ajouter d'autres par leur slug
(ex. `tools/run_tests.sh contrats`).

Livrer une version : changer la version dans `module.json` **et** `pyproject.toml`, construire l'archive, la publier
sur le Portal (nouvelle version du module), ou l'installer dans un Core (`venv/bin/pip install <archive>`,
`manage.py migrate <paquet>`, redémarrage).

## Manifeste `module.json`

| Champ | Rôle |
|---|---|
| `slug` | Identifiant du module, identique à celui du catalogue du Portal |
| `name` | Nom affiché |
| `package` | Nom du paquet Python (le slug avec des `_`) |
| `version` | Version du module (identique à celle de `pyproject.toml`) |
| `min_core_version` / `max_core_version` | Versions du Core compatibles (`max` peut être `null`) |
| `kind` | `demonstration` ou `production` |
| `requires` | Modules nécessaires (slugs), repris de `SMARTOPS_REQUIRES` du paquet (c'est lui que le Core lit) |
| `menu` | Libellé, icône (Line Awesome) et adresse de l'entrée de menu |

Ces champs reprennent ceux d'une version de module dans le Portal (`ModuleVersion` : `version_number`,
`min_core_version`, `max_core_version`). Ils préparent la détection de nouvelles versions et le contrôle
de compatibilité entre le Core et les modules ; le Core ne les lit pas encore.

## Points d'accroche du Core (hooks)

Un module se branche sur le Core par des hooks pluggy (`hookimpls.py`, marqueur `pluggy.HookimplMarker("smartops")`),
déclarés dans `plugins_system/hookspecs.py` du Core. Deux règles valent pour tous :

- seuls les modules **actifs** du registre répondent (un module désinstallé, encore en mémoire jusqu'au
  redémarrage, est ignoré) ;
- un module qui lève une exception est journalisé puis ignoré : la page ou l'action du Core continue.

| Hook | Appelé par le Core | Retour attendu |
|---|---|---|
| `register_menu_items()` | Barre latérale | `[{'label', 'url', 'icon', 'permission'}]` |
| `register_detail_panels(target, obj, request)` | Fiches `client`, `building`, `equipment`, `technician`, `ticket` (gestion) et `technician_ticket` (appli technicien) | `[{'title', 'icon', 'template', 'context', 'order', 'permission'}]` ; le gabarit reçoit `obj`, `request` et `context` |
| `extend_form(form_name, form)` | Formulaires `ticket`, `client`, `building`, `equipment` | Ajoute des champs dans `form.fields` (préfixer leur nom par le module) |
| `form_saved(form_name, form, instance)` | Après l'enregistrement de ces formulaires | Enregistre les champs du module (`form.cleaned_data`) |
| `on_ticket_created(ticket)` | Création d'un ticket (web, appli, API), après validation de la transaction | — |
| `on_ticket_status_change(ticket, old_status, new_status)` | Changement de statut, après validation | — |
| `on_work_period(period, event)` | Session d'équipe `'started'` ou `'ended'`, après validation | — |
| `validate_ticket_action(ticket, action, user, details)` | Avant `start`, `close` (`details['final_status']`), `cancel`, `assign` (`details['technicians']`, `planned_start`, `planned_end`) | Liste de messages bloquants (vide : rien ne bloque) ; API : 409 |
| `deletion_blockers(obj, action)` | Avant `archive` / `delete` d'un client, lieu, équipement, ticket, et `delete` / `deactivate` d'un technicien | Liste de messages bloquants |

Un module peut appeler lui-même ces hooks génériques pour ses propres objets, avec ses propres noms
(`target`, `form_name`) : c'est ainsi qu'un module ouvre sa propre fiche et son propre formulaire aux autres modules.
| `register_dashboard_widgets(request)` | Tableau de bord (droplets, entre les chiffres et l'activité récente) | `[{'key', 'title', 'icon', 'template', 'context', 'url', 'wide', 'order', 'default', 'permission'}]` ; une carte par droplet, `wide` = deux colonnes, `url` = lien « Ouvrir », `key` = identifiant stable du droplet dans le module (`main` par défaut), `default: False` = masqué tant que l'administrateur ne l'active pas (Paramètres > Modules), `context` peut être une fonction, appelée seulement si le droplet est affiché ; l'administrateur place les droplets dans des rangées de 1 à 3 colonnes (« Personnaliser » sur le tableau de bord), repérés par « paquet:key » : ne pas changer la `key` d'un droplet existant |
| `extend_ticket_api(ticket, request)` | Sérialisation d'un ticket dans l'API (application mobile) | Dictionnaire JSON, placé dans `modules[<paquet>]` |

Pas encore appelés par le Core : `enrich_template_context`, `register_periodic_tasks`,
`register_settings_tabs`.

Exemple :

```python
import pluggy

hookimpl = pluggy.HookimplMarker("smartops")


class ContratsPlugin:
    @hookimpl
    def register_detail_panels(self, target, obj, request):
        if target == 'building':
            return [{'title': "Contrats", 'icon': 'la-file-contract', 'permission': 'contrats.view_contrat',
                     'template': 'contrats/_building_panel.html', 'context': {'contrats': ...}}]

    @hookimpl
    def validate_ticket_action(self, ticket, action, user, details):
        if action == 'close' and details.get('final_status') == 'done' and ...:
            return ["Joignez le rapport d'intervention avant de clôturer."]


plugin_implementation = ContratsPlugin()
```

### Droits d'un module

Les droits d'un module sont des permissions Django ordinaires : celles de ses modèles (`view_`, `add_`, `change_`,
`delete_`) et ses permissions métier (`Meta.permissions`). `migrate` les crée à l'installation ; l'écran
Utilisateurs > Rôles et la fiche d'un utilisateur les présentent dans une section au nom du module
(`verbose_name` de son `AppConfig`).

**Vérifier un droit.** Une vue utilise `accounts.permissions.require_permission('paquet.codename', ...)` (toutes
exigées), un gabarit `perms.paquet.codename`, le reste du code `user.has_perm('paquet.codename')`. Jamais un nom de
groupe ni un ancien rôle : l'administrateur compose ses propres rôles. L'accès à l'appli technicien se vérifie par
`accounts.permissions.has_technician_portal(user)`.

**Masquer un élément.** La clé facultative `permission` (une chaîne `'paquet.codename'` ou une liste, toutes
exigées) d'une entrée de menu, d'un droplet ou d'un bloc de fiche le réserve aux comptes qui ont ces permissions.
Sans clé, l'élément est visible de tous. Elle masque seulement : la vue appelée doit vérifier elle-même le droit.

**Langues et sens de lecture.** Le Core est affiché en français, néerlandais, anglais et arabe. En arabe, la page
est en miroir (`dir="rtl"`, menu à droite). Un gabarit de module suit s'il utilise les classes logiques de Tailwind :
`ms-`/`me-` (et non `ml-`/`mr-`), `ps-`/`pe-`, `start-`/`end-`, `text-start`/`text-end`, `border-s`/`border-e`. Le module
fournit ses traductions dans son dossier `locale/ar` ; un texte non traduit reste en français.

**Droits par défaut.** À la première installation, le Core donne les permissions du module aux rôles par défaut
selon l'attribut `default_role_permissions` de l'`AppConfig` :

```python
from django.apps import AppConfig


class ContratsConfig(AppConfig):
    name = 'contrats'
    verbose_name = "Contrats"
    default_role_permissions = {
        'Gestionnaire': ['view_contrat', 'change_contrat', 'renouveler_contrat'],
        'Technicien': ['view_contrat'],
    }
```

- Rôles possibles : `Administrateur`, `Gestionnaire`, `Technicien` (un autre nom est ignoré et journalisé).
- Valeur : une liste de codenames du module (`'codename'` ou `'paquet.codename'`), ou `'__all__'`.
- Sans mention de l'`Administrateur`, il reçoit toutes les permissions du module, pour pouvoir les distribuer.
- Seules les permissions du module sont données : jamais celles du Core ou d'un autre module.
- Appliqué une seule fois par module : une mise à jour ou une réinstallation ne réapplique rien, les choix de
  l'administrateur sont conservés. L'historique des droits trace ces attributions (auteur : système).

**Module désactivé ou désinstallé.** Ses permissions disparaissent des écrans de droits et des droits effectifs,
mais restent en base : enregistrer un rôle ou un utilisateur ne les efface pas, et la réactivation ou la
réinstallation les retrouve telles quelles.

### Journal d'activité

Les créations, modifications et suppressions de tous les modèles d'un module actif sont notées dans le journal
(Paramètres > Journal d'activité), sans rien écrire. Les libellés viennent des `verbose_name` du modèle et de ses champs.

- **Écarter un modèle** (données techniques ou très fréquentes) : `activity_excluded_models = ('Mesure',)` dans
  l'`AppConfig` du module.
- **Modification en masse** : `QuerySet.update()` et `bulk_create()` n'envoient aucun signal et ne sont pas notés.
  Utiliser `activity.recorder.tracked_update(queryset, champ=valeur)` à la place de `update()` quand la trace compte.
- **Champs sensibles** : un champ dont le nom contient `password`, `secret`, `token`, `api_key`, `license_key`, `iban`…
  est masqué (le changement est noté, pas la valeur). Donner un tel nom à tout champ confidentiel.

### Dépendances entre modules

Un module qui a besoin d'un autre le déclare dans le `__init__.py` de son paquet, sans aucun import :

```python
SMARTOPS_REQUIRES = ["contrats"]   # noms de paquets
```

Le Core le lit après l'installation pip : il refuse l'installation (paquet retiré) si un module requis n'est pas
installé et actif, et refuse la désinstallation d'un module tant qu'un module actif en dépend.

### Données d'un module à la désinstallation

La désinstallation retire le paquet pip et la ligne du registre, **jamais les tables** : une réinstallation retrouve
les données. Les clés étrangères vers le Core sont en `PROTECT` ; `deletion_blockers` explique à l'utilisateur
pourquoi une suppression ou un archivage est refusé.

## Règles à respecter pour un module

- Le nom du paquet est le slug avec des `_` ; le point d'entrée pluggy est déclaré dans le groupe `smartops.plugins`.
- Les gabarits HTML doivent être déclarés dans `[tool.setuptools.package-data]` de `pyproject.toml`, sinon ils
  ne sont pas installés par `pip`.
- Toute valeur insérée dans du code Python généré doit passer par `repr()` (apostrophes et guillemets).
- Changer la version dans `module.json` **et** `pyproject.toml` à chaque livraison.
