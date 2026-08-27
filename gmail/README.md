# Filtres Gmail — mode d'emploi

> `mailFilters.xml` est **généré** depuis `config/rules.yaml` par
> `python -m mej.cli filters --export-xml gmail/mailFilters.xml`. Ne pas
> l'éditer à la main : la prochaine génération écraserait les modifications, et
> un test du dépôt échoue si le fichier a divergé des règles.
>
> Ce fichier est la voie sans installation. Si le programme est installé,
> `python -m mej.cli filters --apply` pose les mêmes filtres directement par
> l'API, sans passer par l'import manuel.

## Pourquoi des filtres et pas une routine

Une routine Claude tourne une fois par jour, coûte du quota, et ne voit un mail
que plusieurs heures après son arrivée. Un filtre Gmail s'applique à la seconde
où le mail arrive, gratuitement, même quand aucune session ne tourne. Pour
« ne plus recevoir les pubs et les notifs LinkedIn », c'est le seul bon outil.

Les routines restent utiles pour ce qui demande du jugement : distinguer un vrai
mail d'une personne réelle d'une notification déguisée, par exemple. Les filtres
prennent tout le volume, la routine ne s'occupe plus que du reste.

## Importer les filtres (2 minutes)

1. Ouvrir Gmail sur ordinateur.
2. Roue dentée en haut à droite → **Voir tous les paramètres**.
3. Onglet **Filtres et adresses bloquées**.
4. Tout en bas : **Importer des filtres**.
5. Choisir le fichier `mailFilters.xml` de ce dépôt, puis **Ouvrir le fichier**.
6. Gmail affiche les filtres. Cocher **Appliquer les nouveaux filtres aux
   conversations existantes** si tu veux qu'ils nettoient aussi le passé
   (recommandé), puis **Créer des filtres**.

## Ce que font les filtres

### Protections — passent en premier

| Expéditeurs | Effet |
|---|---|
| a.sotgiu@free.fr, souliergs@gmail.com, sotgiu.tristan@gmail.com, astodge@icloud.com | jamais en spam, toujours important, reste en inbox |
| colas.com, colasway.com, eurovia.com, univ-nantes.fr, etu.univ-nantes.fr | label COLAS-École, jamais en spam, reste en inbox |
| fleckinho.com | label « Contenu payé - à extraire », jamais en spam, reste en inbox |
| messages-noreply@linkedin.com, inmail-hit-reply@linkedin.com | jamais en spam, reste en inbox — ce sont de vrais messages, souvent des recruteurs |

### Le bruit LinkedIn

Ciblent les mails LinkedIn contenant « consulté votre profil », « vues de votre
profil », « vous connaissez peut-être », « félicitez », « anniversaire de
travail », « offres d'emploi », « votre réseau », etc. — c'est-à-dire exactement
le « votre profil a été vu 7 fois cette semaine ».

Effet : label `Notifs-Réseaux` + label `À valider (suppr.)` + archivé + marqué lu
+ jamais marqué important. Ils n'apparaissent plus jamais en inbox.

Les vrais messages LinkedIn sont explicitement exclus par le filtre.

### Les autres réseaux

Tout ce que Gmail classe en `category:social` (Facebook, Instagram, X, TikTok,
Discord, YouTube, Reddit…), sauf les vrais messages LinkedIn. Même traitement.

### La pub

Tout ce que Gmail classe en `category:promotions` — c'est la classification que
Gmail fait déjà tout seul, on ne fait que l'exploiter. Plus une règle sur les
expéditeurs déjà repérés dans la boîte (celio, benjamindeleuze.fr).

Effet : label `Promos` + label `À valider (suppr.)` + archivé + marqué lu.

Les expéditeurs protégés (fleckinho, COLAS, université) sont exclus, au cas où
Gmail les classerait par erreur en promotion — ce qui arrive : `fleckinho.com`
est effectivement classé `category:promotions` par Gmail aujourd'hui.

### Le transactionnel

Finance/crypto, voyage/transport, factures/admin. Ces mails sont utiles à garder
mais n'ont rien à faire en inbox : ils sont labellisés et archivés, jamais
supprimés, jamais mis en spam.

## Le choix qui a été fait : archiver, pas supprimer

Aucun filtre ne met quoi que ce soit à la corbeille. Tout ce qui est identifié
comme pub ou notification est **archivé** (donc hors de l'inbox, invisible au
quotidien) et **flaggé `À valider (suppr.)`**, ce qui l'envoie dans la revue
hebdomadaire du dimanche où la suppression est validée en une fois.

C'est volontaire : c'est le fonctionnement déjà en place, et un filtre qui
supprime silencieusement finit toujours par manger un mail important sans que
personne ne s'en aperçoive.

**Pour passer en suppression directe** malgré tout : dans `config/rules.yaml`,
mettre `settings.allow_trash: true`, puis remplacer `archive: true` par
`trash: true` sur la règle voulue, et régénérer. Le double verrou est
volontaire — une règle qui supprime ne doit jamais s'écrire par distraction.

## Vérifier que ça marche

Une semaine après l'import :

- `label:Notifs-Réseaux newer_than:7d` → doit contenir les LinkedIn de la semaine
- `label:Promos newer_than:7d` → doit contenir les pubs de la semaine
- `in:inbox newer_than:7d` → ne doit plus contenir ni pub ni notif de réseau

Si un mail important s'est fait attraper, ajouter son expéditeur à la règle de
protection correspondante dans `config/rules.yaml`, régénérer le XML et
réimporter — ou lancer `python -m mej.cli filters --apply`.
