# Développer un module SMARTOPS

Chaque module a son propre dépôt, `SMARTOPS_MODULE_<SLUG>` (ex. `SMARTOPS_MODULE_VISITE_CHANTIER`), avec à la racine :

```
module.json          manifeste : identité, version, compatibilité, menu, modules requis
pyproject.toml       paquet pip (smartops-plugin-<slug>) + point d'entrée pluggy (groupe smartops.plugins)
<paquet>/            code Python (le slug avec des « _ »), gabarits, migrations
tools/build_archive.py   construit dist/<paquet>-<version>.tar.gz (archive publiée sur le Portal)
tools/run_tests.sh       tests dans le Core, base en mémoire
```

Les dépôts des modules requis sont clonés à côté (`../SMARTOPS_MODULE_<SLUG>`), le Core dans `../SMARTOPS`.
`tools/run_tests.sh` ajoute d'office les modules requis ; on peut en ajouter d'autres par leur slug
(ex. `tools/run_tests.sh protection-incendie-passive`).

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
| `register_menu_items()` | Barre latérale | `[{'label', 'url', 'icon'}]` |
| `register_detail_panels(target, obj, request)` | Fiches `client`, `building`, `equipment`, `technician`, `ticket` (gestion) et `technician_ticket` (appli technicien) | `[{'title', 'icon', 'template', 'context', 'order'}]` ; le gabarit reçoit `obj`, `request` et `context` |
| `extend_form(form_name, form)` | Formulaires `ticket`, `client`, `building`, `equipment` | Ajoute des champs dans `form.fields` (préfixer leur nom par le module) |
| `form_saved(form_name, form, instance)` | Après l'enregistrement de ces formulaires | Enregistre les champs du module (`form.cleaned_data`) |
| `on_ticket_created(ticket)` | Création d'un ticket (web, appli, API), après validation de la transaction | — |
| `on_ticket_status_change(ticket, old_status, new_status)` | Changement de statut, après validation | — |
| `on_work_period(period, event)` | Session d'équipe `'started'` ou `'ended'`, après validation | — |
| `validate_ticket_action(ticket, action, user, details)` | Avant `start`, `close` (`details['final_status']`), `cancel`, `assign` (`details['technicians']`, `planned_start`, `planned_end`) | Liste de messages bloquants (vide : rien ne bloque) ; API : 409 |
| `deletion_blockers(obj, action)` | Avant `archive` / `delete` d'un client, lieu, équipement, ticket, et `delete` / `deactivate` d'un technicien | Liste de messages bloquants |

Un module peut appeler lui-même ces hooks génériques pour ses propres objets, avec ses propres noms
(`target`, `form_name`) : c'est ainsi que Chantiers ouvre sa fiche, son formulaire et son onglet Relevé aux modules de métier.
| `register_dashboard_widgets(request)` | Tableau de bord (droplets, entre les chiffres et l'activité récente) | `[{'key', 'title', 'icon', 'template', 'context', 'url', 'wide', 'order', 'default'}]` ; une carte par droplet, `wide` = deux colonnes, `url` = lien « Ouvrir », `key` = identifiant stable du droplet dans le module (`main` par défaut), `default: False` = masqué tant que l'administrateur ne l'active pas (Paramètres > Modules), `context` peut être une fonction, appelée seulement si le droplet est affiché ; l'administrateur place les droplets dans des rangées de 1 à 3 colonnes (« Personnaliser » sur le tableau de bord), repérés par « paquet:key » : ne pas changer la `key` d'un droplet existant |
| `extend_ticket_api(ticket, request)` | Sérialisation d'un ticket dans l'API (application mobile) | Dictionnaire JSON, placé dans `modules[<paquet>]` |

Pas encore appelés par le Core : `enrich_template_context`, `register_periodic_tasks`,
`register_settings_tabs`.

Exemple :

```python
import pluggy

hookimpl = pluggy.HookimplMarker("smartops")


class ChantiersPlugin:
    @hookimpl
    def register_detail_panels(self, target, obj, request):
        if target == 'building':
            return [{'title': "Chantiers", 'icon': 'la-hard-hat',
                     'template': 'chantiers/_building_panel.html', 'context': {'chantiers': ...}}]

    @hookimpl
    def validate_ticket_action(self, ticket, action, user, details):
        if action == 'close' and details.get('final_status') == 'done' and ...:
            return ["Déclarez les points posés avant de clôturer."]


plugin_implementation = ChantiersPlugin()
```

### Dépendances entre modules

Un module qui a besoin d'un autre le déclare dans le `__init__.py` de son paquet, sans aucun import :

```python
SMARTOPS_REQUIRES = ["chantiers"]   # noms de paquets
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
