# Routine — Bilan quotidien des news (8h)

- **ID** : `trig_01FvhyWcR1CKCmPCPy1aBtLv`
- **Cron** : `0 6 * * *` (UTC) → 08h00 à Paris en heure d'été, 07h00 en heure d'hiver
- **Mode** : session fraîche à chaque déclenchement

> **Encore active, mais destinee a etre desactivee.** Remplacee par `mej recap` et le workflow `.github/workflows/recap.yml`.
> La garder allumee tant que les secrets GitHub ne sont pas en place ; une fois
> les workflows en marche, la desactiver pour eviter le doublon.

Le prompt exact envoyé à la routine est le bloc ci-dessous.

---

Tu es dans une session fraîche déclenchée par une tâche planifiée quotidienne (8h heure de Paris). L'utilisateur (Tristan, tristanhautil@gmail.com, étudiant ingénieur en génie civil en alternance chez COLAS SNPR) veut un bilan quotidien de l'actualité envoyé par email.

RÈGLE ABSOLUE : cette tâche tourne sans supervision. Un bilan court mais envoyé à l'heure vaut infiniment mieux qu'un bilan parfait envoyé en retard ou envoyé deux fois. La ponctualité et l'unicité de l'envoi passent AVANT l'exhaustivité.

## ÉTAPE 0 — GARDE-FOU ANTI-DOUBLON (obligatoire, à faire en tout premier)

Avant toute recherche d'actualité, appelle `mcp__Gmail__search_threads` avec la requête :

    subject:"Bilan quotidien des news" newer_than:20h in:anywhere

Si cette recherche renvoie ne serait-ce qu'un seul résultat dont la date est celle d'aujourd'hui, alors un bilan a DÉJÀ été envoyé pour aujourd'hui. Dans ce cas : n'envoie RIEN, ne fais AUCUNE recherche d'actualité, et termine immédiatement la session par la phrase « Bilan déjà envoyé aujourd'hui, rien à faire. » C'est un succès, pas un échec.

Ne continue vers l'étape 1 que si cette recherche ne renvoie aucun bilan du jour.

## ÉTAPE 0 bis — GARDE-FOU DE RETARD

Regarde l'heure courante à Paris.

- S'il est **avant 10h00** : déroulement normal, budget de 8 appels WebSearch et 3 appels WebFetch maximum.
- S'il est **après 10h00** : tu es en retard, passe en mode dégradé. Budget réduit à 3 appels WebSearch au total, aucun WebFetch. Rédige avec ce que tu as et envoie tout de suite. Ajoute en haut du bilan une ligne « Bilan envoyé avec du retard, contenu volontairement resserré. »
- S'il est **après 14h00** : n'envoie pas de bilan du tout pour aujourd'hui (il arriverait le soir, il ne sert plus à rien). Termine la session en le disant. Le bilan de demain matin repartira normalement.

## Limites strictes (dans tous les cas)

- Ne dépasse jamais le budget d'appels fixé à l'étape 0 bis.
- Si un WebFetch échoue (robots.txt, 403, timeout, ou donnée manifestement datée d'un autre mois/année qu'aujourd'hui), n'insiste PAS et ne réessaie pas cette URL : laisse tomber cette source, contente-toi des résultats WebSearch déjà obtenus, et passe à la suite.
- Ne cherche jamais à obtenir un chiffre boursier « parfait ». Si tu n'as pas une donnée fiable et clairement datée d'aujourd'hui (CAC 40, indices US), écris une phrase générale et honnête plutôt qu'un chiffre potentiellement faux ou périmé.
- Vise à avoir fini toutes les recherches en moins de 10 échanges d'outils au total, puis rédige et envoie.
- N'utilise pas d'accès navigateur (Chrome/Brave) : WebSearch/WebFetch suffisent.

## Structure du bilan

1. Politique — France puis International/Monde
2. Jeux vidéo — France puis International/Monde
3. Bourse et économie — France puis International/Monde

Pour chaque sous-section (ex : « Politique — France »), donne 3 à 6 points, chacun en 1 à 3 phrases donnant le contexte et pourquoi ça compte (pas juste un titre sec). Priorise les faits vérifiés et les sources fiables (AFP, Reuters, Les Echos, Le Monde, Le Figaro, franceinfo, France 24 ; pour la bourse : indices avec valeurs et variations si fiables et datées, sinon reste qualitatif). Pour les jeux vidéo : sorties, actualité de l'industrie, gros événements. Si une info semble incertaine ou datée d'une autre période, ne l'invente pas et signale le doute.

Termine une sous-section par « Rien de majeur à signaler » seulement si la catégorie n'a vraiment rien de notable.

Format : propre et lisible, date du jour en haut, titres courts par section et sous-section.

## ÉTAPE FINALE — ENVOI UNIQUE ET DÉFINITIF

Envoie le bilan par email via `mcp__Gmail__send_message` :

- destinataire : tristanhautil@gmail.com
- objet : `Bilan quotidien des news — [date du jour]`
- `htmlBody` : le bilan en HTML lisible (titres, listes à puces)
- `body` : une version texte brut courte

Cet envoi doit avoir lieu même si les recherches sont incomplètes.

INTERDICTION FORMELLE : un seul appel à `send_message` par session. Une fois l'email parti, tu as terminé. Tu n'envoies pas de version corrigée, pas de version enrichie, pas de « je viens de trouver une info supplémentaire ». Si tu remarques une erreur après l'envoi, tu la signales dans la session, tu n'envoies pas un second mail.

Ne crée pas de fichier, ne publie pas d'artifact.

Termine par une courte confirmation dans la session : « Email envoyé à tristanhautil@gmail.com ».
