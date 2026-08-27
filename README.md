# Micheline et Jean-Jacques

Deux automatismes pour la boîte `tristanhautil@gmail.com` :

- **le tri du courrier** — des filtres Gmail natifs qui agissent à l'arrivée du
  mail, plus un rattrapage pour ce qu'ils ne savent pas classer ;
- **le bilan quotidien des news** — rédigé et envoyé chaque matin à 8h.

Les deux tournaient auparavant comme tâches planifiées Claude. Elles étaient
fragiles : bilan absent un jour, envoyé trois fois le lendemain, puis à 19h45.
Le [diagnostic](docs/diagnostic-2026-08-27.md) détaille les trois causes. Ce
dépôt les remplace par du code testé, déclenché par GitHub Actions.

## Ce qu'il y a dedans

```
config/rules.yaml     Les règles de tri. Source de vérité unique.
mej/                  Le programme.
  rules.py            Modèle de règles et moteur de classification
  filters.py          Génération et synchronisation des filtres Gmail natifs
  triage.py           Rattrapage de ce que les filtres n'ont pas classé
  sweep.py            Archivage en masse de l'arriéré
  recap.py            Bilan des news, avec ses garde-fous
  gmail_client.py     Couche Gmail : cache de labels, lots de 1000, retries
  auth.py             OAuth Google, local ou CI
  cli.py              Ligne de commande
tests/                117 tests, sans aucun appel réseau
.github/workflows/    Les déclenchements
gmail/mailFilters.xml Filtres importables à la main — généré, pas écrit
```

Le point important : `config/rules.yaml` alimente **à la fois** les filtres
Gmail natifs et le triage Python. Les deux ne peuvent donc pas diverger, et le
fichier XML est régénéré depuis les mêmes règles.

## Mise en route

### 1. Installer

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q                 # 117 tests, aucun réseau requis
```

### 2. Autoriser l'accès Gmail

Dans [Google Cloud Console](https://console.cloud.google.com/) : créer un
projet, activer l'**API Gmail**, puis créer un identifiant OAuth de type
**Application de bureau**. Télécharger le JSON dans `credentials.json` à la
racine du dépôt (il est dans `.gitignore`).

```bash
cp .env.example .env      # puis remplir
python -m mej.cli auth    # ouvre le navigateur, écrit token.json
```

Les permissions demandées sont `gmail.modify` et `gmail.settings.basic`. La
suppression définitive n'est **pas** dans la liste : même un bug ne peut pas
vider la boîte.

### 3. Poser les filtres

```bash
python -m mej.cli labels --apply     # crée les labels manquants
python -m mej.cli filters            # à blanc : montre ce qui serait fait
python -m mej.cli filters --apply    # écrit pour de vrai
```

À partir de là, la pub, les notifications de réseaux sociaux et les
« votre profil a été vu 7 fois » n'arrivent plus en inbox. C'est instantané et
ça ne consomme rien : Gmail applique les filtres lui-même, à la réception.

La synchronisation est idempotente — la relancer ne fait rien tant que les
règles n'ont pas changé — et elle ne touche jamais aux filtres créés à la main :
elle ne supprime que ceux qu'elle a posés, reconnaissables à un marqueur.

### 4. Rattraper les mails déjà là

```bash
python -m mej.cli triage                        # à blanc
python -m mej.cli triage --apply
```

Puis l'arriéré, une passe à la fois, en regardant le compte avant d'écrire :

```bash
python -m mej.cli sweep                          # à blanc, les 5 passes
python -m mej.cli sweep --pass vieux-non-lus --apply
```

Les passes archivent, elles ne suppriment rien. Détail des requêtes et de leur
justification dans [gmail/backlog-sweep.md](gmail/backlog-sweep.md).

### 5. Le bilan des news

Demande une clé API Anthropic dans `.env` (`ANTHROPIC_API_KEY`).

```bash
python -m mej.cli recap --dry-run    # affiche le bilan sans l'envoyer
python -m mej.cli recap              # envoie, si les garde-fous le permettent
```

### 6. Automatiser

Dans les réglages GitHub du dépôt, ajouter deux secrets :

| Secret | Contenu |
|---|---|
| `GMAIL_TOKEN_JSON` | le contenu de `token.json` |
| `ANTHROPIC_API_KEY` | la clé API Anthropic |

Les workflows prennent le relais :

| Workflow | Déclenchement | Ce qu'il fait |
|---|---|---|
| [`recap.yml`](.github/workflows/recap.yml) | 06:00 **et** 07:00 UTC | Bilan des news |
| [`tri-mail.yml`](.github/workflows/tri-mail.yml) | 21:00 UTC | Filtres + triage |
| [`ci.yml`](.github/workflows/ci.yml) | chaque push | Les tests |

## Les garde-fous

Chacun répond à une panne réellement observée.

**Le bilan ne part qu'une fois par jour.** Avant d'écrire quoi que ce soit, le
programme cherche dans Gmail un bilan portant la date du jour. S'il en trouve
un, il s'arrête. Le 25 août, trois bilans étaient partis en onze minutes.

**Le bilan ne part qu'à la bonne heure.** La décision se prend en heure de
Paris, jamais en UTC. Avant 8h il est trop tôt et le programme ne fait rien ;
entre 10h et 14h il passe en version courte ; après 14h il renonce — un bilan
du matin arrivé le soir n'intéresse personne. Le 27 août, un bilan déclenché à
8h30 est parti à 19h45.

**Le changement d'heure ne décale plus rien.** Le cron GitHub est en UTC et ne
suit pas l'heure d'été. Le workflow se déclenche donc à 06:00 **et** 07:00 UTC
toute l'année, et la borne « avant 8h à Paris, ne rien faire » fait que seule
la bonne exécution agit. Plus rien à recaler deux fois par an.

**Le triage ne retraite jamais deux fois le même mail.** L'ancienne routine
écartait les mails déjà classés avec `-label:` dans la requête Gmail. Ça ne
marche pas : sur une recherche de threads, Gmail retient le thread entier dès
qu'un seul message correspond. Le programme lit maintenant `labelIds` et saute
lui-même ce qui porte déjà un label de tri.

**Les protections valent aussi côté serveur.** Le triage s'arrête à la première
règle qui correspond, donc une protection placée en tête suffit. Gmail, lui,
applique *tous* les filtres qui correspondent — l'ordre n'y protège rien. Les
filtres générés recopient donc les protections en négatif. Sans ça, un vrai
message de recruteur LinkedIn contenant le mot « félicitez » serait archivé.

**Rien n'est jamais supprimé.** Aucun chemin du programme ne met quoi que ce
soit à la corbeille, et un test le vérifie sur l'ensemble des règles. Le bruit
est archivé et flaggé `À valider (suppr.)` ; la suppression reste une décision
humaine, prise à la revue du dimanche.

**Toutes les commandes qui écrivent tournent à blanc par défaut.** Il faut
`--apply`. Sur une boîte de 10 000 mails, une requête mal écrite se répare mal.

## Modifier les règles

Tout se passe dans `config/rules.yaml`. L'ordre compte : la première règle qui
correspond gagne, les protections vont en haut.

```yaml
- id: ma-regle
  description: À quoi elle sert
  match:
    from: [exemple.com]          # domaine, sous-domaines, ou adresse entière
    has_words: ["une phrase"]    # OU logique entre les phrases
    category: promotions         # promotions, social, updates, forums, personal
    not_from: [ami@exemple.com]  # exceptions
  actions:
    labels: ["Promos"]
    flag_for_review: true        # ajoute « À valider (suppr.) »
    archive: true
    mark_read: true
  native_filter: true            # false = triage seulement
```

Ensuite :

```bash
pytest -q
python -m mej.cli filters --export-xml gmail/mailFilters.xml   # garde le XML à jour
python -m mej.cli filters --apply
```

Le fichier de règles est validé au chargement : critère inconnu, identifiant en
double, règle qui ne fait rien, suppression sans autorisation explicite — tout
ça échoue au démarrage plutôt qu'en production. Un test vérifie par ailleurs que
`gmail/mailFilters.xml` n'a pas divergé des règles.

## La transition depuis les tâches planifiées

Les trois routines Claude existantes ont été corrigées et **restent actives** :
elles assurent le service tant que les secrets GitHub ne sont pas en place.
Leurs prompts sont versionnés dans [`routines/`](routines/).

Une fois les workflows en marche, désactiver « Bilan quotidien des news » et
« Tri quotidien de la boîte mail » pour éviter le doublon. La revue hebdomadaire
du dimanche, elle, garde tout son sens : c'est le moment où la suppression est
validée à la main.

En attendant, si les deux tournent, aucun dégât : le garde-fou anti-doublon du
bilan interroge Gmail, donc le second passage ne renverra rien.

## Sans installer quoi que ce soit

Si brancher l'API est trop lourd, [`gmail/mailFilters.xml`](gmail/mailFilters.xml)
s'importe directement dans Gmail : Paramètres → Filtres et adresses bloquées →
Importer des filtres. Mode d'emploi dans [gmail/README.md](gmail/README.md).
C'est le même jeu de règles, généré depuis le même fichier.
