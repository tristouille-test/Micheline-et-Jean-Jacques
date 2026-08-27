# Vider l'arriéré : ~9 800 threads en inbox

## L'état des lieux au 27 août 2026

```
INBOX          9 821 threads   dont 7 648 non lus
Déjà triés     ~750 threads  (tous labels de tri confondus, après 4 jours de routine)
```

À ce rythme, la routine mettrait plus de six semaines à finir — en consommant
chaque jour le quota qui manque au bilan des news. Ce n'est pas le bon outil.

## Ce qu'il y a vraiment dans ces 9 800 mails

Un échantillonnage des threads les plus anciens montre que le gros n'est **pas**
de la pub. C'est du courrier ordinaire jamais archivé :

- mails de famille (a.sotgiu@free.fr, souliergs@gmail.com)
- université de Nantes, Polytech, stages et alternance
- recruteurs (Apave, Bouygues Construction, groupe Pigeon, EJL)
- partages Google Drive et reçus de formulaires
- mails auto-envoyés à soi-même avec grosses pièces jointes (jusqu'à 35 Mo)

D'où l'approche ci-dessous : plutôt que de faire lire 9 800 mails à un modèle,
on fait quelques recherches Gmail et on archive par paquets. Compter 10 minutes.

## La méthode

Dans Gmail sur ordinateur, pour chaque requête ci-dessous :

1. Coller la requête dans la barre de recherche, Entrée.
2. Cocher la case de sélection en haut à gauche.
3. Cliquer sur **« Sélectionner les N conversations correspondant à cette recherche »**
   (le lien apparaît juste au-dessus de la liste — sans ce clic, seuls les 50
   mails affichés sont sélectionnés).
4. Cliquer sur **Archiver** (l'icône boîte avec une flèche vers le bas).

Archiver ne supprime rien. Tout reste retrouvable par la recherche, et
`in:archive` permet de tout revoir.

## Les requêtes, dans l'ordre

### 1. Le plus vieux et le jamais lu — le gros du volume

```
in:inbox is:unread older_than:1y
```

Non lu depuis plus d'un an : par définition, ça ne sera jamais lu. **Archiver.**

### 2. Ce que Gmail a déjà classé comme pub ou réseau social

```
in:inbox (category:promotions OR category:social) older_than:30d
```

**Archiver.** Si tu veux carrément t'en débarrasser, mettre à la corbeille à la
place — c'est récupérable 30 jours.

### 3. Les notifications automatiques sans intérêt rétrospectif

```
in:inbox older_than:6m from:(drive-shares-dm-noreply@google.com OR forms-receipts-noreply@google.com OR noreply@github.com OR no-reply@accounts.google.com)
```

**Archiver.**

### 4. Les mails que tu t'es envoyés à toi-même

```
in:inbox from:me to:me older_than:6m
```

Ce sont des transferts de fichiers vers toi-même, souvent très lourds. Ils
n'ont plus rien à faire en inbox. **Archiver.** (Pour libérer de l'espace de
stockage, voir aussi `larger:10M older_than:1y` et supprimer au cas par cas.)

### 5. Le transactionnel ancien, déjà couvert par les filtres

```
in:inbox older_than:3m (label:Finance/Crypto OR label:Voyage OR label:Admin-Factures OR label:Promos OR label:Notifs-Réseaux)
```

Ces mails ont déjà leur label mais sont restés en inbox. **Archiver.**

### 6. Ce qui reste

```
in:inbox older_than:1y
```

Ce qui subsiste après les cinq passes est du courrier réel. À parcourir vite
fait à l'œil, étoiler ce qui compte, archiver le reste en bloc.

## Après

Une fois l'arriéré vidé, `in:inbox` devrait tomber à quelques centaines de
threads. Les filtres de `mailFilters.xml` empêchent qu'il se reconstitue, et
la routine de tri quotidienne (60 mails récents par soir) suffit largement à
tenir le rythme d'arrivée.
