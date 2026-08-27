# Diagnostic — le bilan de 8h ne marche plus (25 → 27 août 2026)

## Symptômes rapportés

« Un souci chaque jour depuis 4 jours » sur le bilan quotidien des news de 8h.

## Ce qui a réellement été observé

Recherche Gmail `subject:"Bilan quotidien des news" newer_than:14d in:anywhere` :

| Jour | Bilans envoyés | Heures (UTC) | Attendu |
|---|---|---|---|
| 24 août | **0** | — | 1 à 06h00 |
| 25 août | **3** | 06h21, 06h26, 06h32 | 1 à 06h00 |
| 26 août | **2** | 06h36, 06h39 | 1 à 06h00 |
| 27 août | **2** | 10h21, **17h45** | 1 à 06h00 |

Donc deux symptômes distincts : des **doublons** (2 à 3 bilans par jour) et un
**retard massif** (le 27, la routine s'est déclenchée à 06h30 UTC et l'email
n'est parti qu'à 17h45 UTC, soit 9h40 plus tard, ~19h45 heure de Paris).

Côté routine, le 27 août :

```
Bilan quotidien des news : fired_at 06:30:08Z → finished_at 17:45:29Z
Tri quotidien de la boîte mail : fired_at 06:15:01Z → finished_at 17:50:14Z
```

Les deux sessions ont tourné (ou attendu) plus de onze heures, et se sont
débloquées quasiment en même temps, en fin de journée.

## Bug n°1 — les deux routines lourdes se déclenchaient à la même heure

`Bilan quotidien des news` et `Tri quotidien de la boîte mail` étaient toutes
les deux en `0 6 * * *`. Elles démarraient donc ensemble et se partageaient la
même fenêtre de quota (`rateLimitType: five_hour`). Le tri de boîte mail est de
très loin le plus gourmand des deux — voir bug n°2 — et affamait le bilan.

**Correctif** : le tri de boîte mail passe à `0 21 * * *` (23h à Paris). Plus
aucun recouvrement avec le créneau du matin.

## Bug n°2 — le tri de boîte mail re-traitait chaque jour les mêmes mails

Le prompt du tri demandait de chercher :

```
in:inbox older_than:1y   (les threads « qui n'ont encore aucun des labels ci-dessus »)
```

et de traiter « environ 200 à 400 threads » par jour.

Or l'exclusion par label ne fonctionne pas de façon fiable sur une recherche de
**threads** : Gmail retient un thread entier dès qu'un seul de ses messages
correspond. Vérifié en conditions réelles — la requête

```
in:inbox older_than:1y -label:Label_3 -label:Label_4 -label:Label_5 -label:Label_6
                       -label:Label_7 -label:Label_8 -label:Label_10 -label:Label_11
```

renvoie malgré tout des threads portant `Label_3`, `Label_6`, `Label_8` et
`Label_10`, c'est-à-dire des threads **déjà triés les jours précédents**.

Conséquence : la routine repartait chaque matin sur le même lot déjà classé,
brûlait son quota pour rien, et n'avançait quasiment pas. Le compteur le
confirme — après quatre jours de tri à « 200-400 threads par jour », soit
800 à 1 600 threads annoncés, le total réellement labellisé est de ~750 threads
pour 9 821 threads en inbox.

**Correctif** : la routine ne s'appuie plus sur `-label:` dans la requête. Elle
lit le champ `labelIds` renvoyé par `search_threads` et saute elle-même tout
thread portant déjà un label de tri. Le lot quotidien passe de 200-400 à
60 threads récents + 40 threads d'arriéré maximum.

## Bug n°3 — l'envoi de l'email était la dernière étape, sans garde-fou

Le prompt du bilan plaçait l'envoi Gmail tout à la fin, après toutes les
recherches, et ne disait rien sur le cas « je suis très en retard » ni sur le
cas « un bilan a déjà été envoyé aujourd'hui ». D'où :

- le retard du 27 août : la session, débloquée à 17h45, a quand même fait tout
  son parcours de recherche avant d'envoyer, au lieu d'envoyer immédiatement ;
- les doublons des 25 et 26 août : rien n'empêchait une deuxième session (ou
  une relance manuelle) d'envoyer un second bilan pour la même journée.

**Correctifs** ajoutés au prompt :

1. **Garde-fou anti-doublon**, en toute première étape : rechercher
   `subject:"Bilan quotidien des news" newer_than:20h in:anywhere` et s'arrêter
   net si un bilan du jour existe déjà.
2. **Garde-fou de retard** : si la session démarre après 10h (Paris), passer en
   mode dégradé — 3 recherches maximum puis envoi immédiat.
3. **Un seul envoi, définitif** : interdiction explicite d'envoyer une version
   « améliorée » après coup.

## Ce qui restait à traiter en dehors des routines

L'inbox contient 9 821 threads dont 7 648 non lus. L'échantillonnage montre que
la majorité n'est pas de la pub mais du courrier ordinaire jamais archivé
(famille, université de Nantes, recruteurs, partages Google Drive, mails
auto-envoyés avec pièces jointes). Faire classer ça par un modèle, thread par
thread, coûterait des semaines de quota pour un résultat qu'une poignée de
recherches Gmail obtient en quelques minutes.

D'où les deux livrables complémentaires : `gmail/mailFilters.xml` pour le
courrier à venir, et `gmail/backlog-sweep.md` pour l'arriéré.

## Suite donnée

Les trois routines ont d'abord été corrigées en place, le temps de rétablir le
service. Elles ont ensuite été réimplémentées en code dans ce dépôt, où chaque
garde-fou décrit ci-dessus est couvert par un test :

| Bug | Correctif | Test |
|---|---|---|
| Collision de créneau | `recap.yml` à 6h/7h UTC, `tri-mail.yml` à 21h UTC | — |
| `-label:` inopérant | `triage.already_sorted` lit `labelIds` | `TestAlreadySorted` |
| Doublons de bilan | `recap.already_sent_today` interroge Gmail | `TestDuplicateGuard` |
| Bilan hors délai | `recap.decide_mode`, en heure de Paris | `TestScheduleGuards` |
| Décalage heure d'hiver | borne « avant 8h à Paris, ne rien faire » | `TestDaylightSaving` |

Un bug supplémentaire, absent de l'analyse initiale, est apparu en écrivant le
code : Gmail applique **tous** les filtres qui correspondent, sans notion
d'ordre. Une protection placée en tête des règles ne protège donc rien côté
serveur, contrairement au triage Python qui s'arrête à la première
correspondance. Les filtres générés recopient désormais les protections en
négatif (`filters.inherited_exclusions`, couvert par
`TestExclusionInheritance`). Sans cela, un vrai message de recruteur LinkedIn
contenant le mot « félicitez » aurait été archivé.
