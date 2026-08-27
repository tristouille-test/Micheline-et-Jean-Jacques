# Micheline et Jean-Jacques

Configuration des tâches planifiées (« Routines ») et du filtrage Gmail
de tristanhautil@gmail.com.

Ce dépôt est la **source de vérité** des prompts utilisés par les routines.
Les routines elles-mêmes vivent côté Claude (Routines / scheduled triggers) ;
les fichiers de `routines/` en sont la copie versionnée. Quand on modifie un
prompt ici, il faut le re-pousser dans la routine correspondante (voir les
identifiants en tête de chaque fichier).

## Les routines

| Routine | Cron (UTC) | Heure de Paris (été) | Fichier |
|---|---|---|---|
| Bilan quotidien des news | `0 6 * * *` | 08h00 | [routines/bilan-quotidien-news.md](routines/bilan-quotidien-news.md) |
| Tri quotidien de la boîte mail | `0 21 * * *` | 23h00 | [routines/tri-quotidien-mail.md](routines/tri-quotidien-mail.md) |
| Revue hebdo spam/pub | `0 8 * * 0` | 10h00 le dimanche | [routines/revue-hebdo-suppression.md](routines/revue-hebdo-suppression.md) |

Plus une routine à déclenchement unique, `trig_01ES6j8vvnPZj9wftTgacVfH`, qui
enverra une notification le 25 octobre 2026 pour rappeler de recaler les crons
au passage à l'heure d'hiver.

> **Attention heure d'hiver.** Le cron est évalué en UTC, il ne connaît pas
> l'heure d'été. `0 6 * * *` = 08h00 à Paris de fin mars à fin octobre, mais
> **07h00 en hiver**. Le 25 octobre 2026, il faudra passer le bilan sur
> `0 7 * * *` et le tri sur `0 22 * * *` ; le rappel est programmé.

## Le filtrage Gmail

Les routines ne sont **pas** le bon outil pour empêcher les pubs d'arriver :
elles tournent une fois par jour et consomment du quota. Les filtres natifs
Gmail sont instantanés, gratuits et s'appliquent au moment où le mail arrive.

- [gmail/README.md](gmail/README.md) — mode d'emploi de l'import (2 min) et description des 15 filtres
- [gmail/mailFilters.xml](gmail/mailFilters.xml) — le fichier de filtres à importer dans Gmail
- [gmail/backlog-sweep.md](gmail/backlog-sweep.md) — procédure pour vider les ~9 800 mails déjà en inbox

## Diagnostic du 27 août 2026

Voir [docs/diagnostic-2026-08-27.md](docs/diagnostic-2026-08-27.md) pour le détail
des trois bugs trouvés et de ce qui a été corrigé.
