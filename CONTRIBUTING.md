# Contribuer à SMARTOPS

Merci de votre intérêt pour SMARTOPS ! Ce guide explique comment proposer une correction ou une évolution.
Le projet est rédigé en français (code commenté, interface, documentation) ; les identifiants du code restent en
anglais.

## Avant de commencer

- **Une faille de sécurité ?** Ne créez pas d'issue publique : suivez [SECURITY.md](SECURITY.md).
- **Un bug ou une idée ?** Cherchez d'abord dans les [issues](https://github.com/mouedarbi/SMARTOPS/issues)
  existantes, puis ouvrez-en une avec le modèle adapté.
- **Un changement important ?** Décrivez-le dans une issue avant d'écrire le code, pour en discuter l'approche.

En participant, vous acceptez le [code de conduite](CODE_OF_CONDUCT.md).

## Environnement de développement

Prérequis : Python 3.13+, Git ; MySQL 8.0+ pour reproduire la production (SQLite suffit pour développer).

```bash
git clone https://github.com/mouedarbi/SMARTOPS.git
cd SMARTOPS
python3 -m venv venv
source venv/bin/activate          # Windows : .\venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env              # puis renseignez SECRET_KEY (voir le README)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Sans `DATABASE_URL`, SMARTOPS utilise une base SQLite locale (`db.sqlite3`). L'installation complète avec MySQL est
décrite dans le [README](README.md#installation).

## Tests

Toute contribution est livrée avec ses tests, et la suite complète doit passer :

```bash
python manage.py test                                        # base configurée (MySQL en production)
DATABASE_URL=sqlite:///test.sqlite3 python manage.py test    # SQLite
```

Le CI (GitHub Actions) exécute la suite à chaque pull request ; une PR n'est fusionnée que si elle est verte.

Attendus :

- un test qui échoue sans votre changement et passe avec lui ;
- pour une vue : les cas visiteur anonyme, compte sans la permission (403), compte avec la permission ;
- aucun test désactivé (`skip`, `expectedFailure`) ni assertion affaiblie pour faire passer la suite ;
- le nombre de tests ne baisse pas.

## Règles du code

- **Permissions** : toute vue est protégée par `require_permission` (ou `login_only` si elle est ouverte à tout
  compte connecté) ; toute vue de l'API déclare ses permissions. Les permissions sont déclarées dans
  `accounts/permissions.py` ; aucun contrôle d'accès par rôle ni par nom de groupe. Un test vérifie que chaque route
  est couverte. Voir la section [Rôles et permissions](README.md#rôles-et-permissions) du README.
- **Migrations** : générées avec `python manage.py makemigrations`, réversibles quand c'est possible ;
  `python manage.py makemigrations --check` ne doit rien détecter.
- **Traductions** : tout texte affiché passe par `gettext` / `{% trans %}` (français, néerlandais, anglais, arabe).
- **Droite à gauche** : l'arabe inverse la mise en page. Utiliser les classes logiques de Tailwind (`ms-`/`me-`,
  `ps-`/`pe-`, `start-`/`end-`, `text-start`/`text-end`, `border-s`/`border-e`), jamais `ml-`, `left-`, `text-right`…
- **Style** : en-tête de fichier, docstrings et commentaires en français, sur le modèle des fichiers existants.
- **Modules** : une fonctionnalité propre à un métier ou à un client se développe en module, pas dans le core —
  voir [Développer un module](docs/developper-un-module.md).

## Proposer une pull request

1. Une issue décrit le besoin ; une branche par sujet, depuis `main` (`feat/…`, `fix/…`, `docs/…`).
2. Des commits clairs, en français, qui expliquent le pourquoi.
3. Une PR qui référence l'issue (`Closes #N`) et remplit le modèle : ce qui change, comment c'est testé.
4. La PR est relue ; elle est fusionnée (en « squash ») par le mainteneur une fois le CI vert.

Ne committez jamais de secret (`.env`, mots de passe, clés) ni de donnée propre à un client.

## Licence

En contribuant, vous acceptez que votre contribution soit publiée sous la [licence MIT](LICENSE) du projet.
