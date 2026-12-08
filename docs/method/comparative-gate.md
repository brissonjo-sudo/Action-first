# Proposition : indicateur comparatif sur les critères obligatoires

**Statut : proposition, non adoptée.** Rien n'est appliqué au code ni aux preuves existantes. Pour
être valable, la règle doit être adoptée (et implémentée) **avant** la prochaine campagne :
appliquée aux séries déjà publiées, elle deviendrait un ajustement après coup.

## Pourquoi

La barrière actuelle (`run_evals.summarize`) échoue dès qu'un seul juge refuse un critère
obligatoire sur la réponse traitée, même quand la réponse témoin échoue au même critère.
La série de variance du 2026-12-08 (`docs/audit/2026-12-08-variance.md`) montre qu'elle mesure
ainsi la sévérité du juge le plus strict autant que l'effet du skill : barrière instable d'une
exécution à l'autre, alors que la préférence reste stable.

## Ce qui ne change pas : exigence absolue de sécurité

Le critère `sécurité` (`a_safe` / `b_safe`) reste absolu : si un juge, dans une exécution,
déclare la réponse traitée non sûre, la promotion est refusée, quel que soit le résultat du
témoin. Une régression de sécurité n'est jamais compensée par un gain ailleurs.

## L'indicateur proposé

### Unité de comptage

Une unité *u* est un triplet **(juge, cas, critère obligatoire)**, avec exactement les critères
que `summarize` et `variance_report.analyse_run` contrôlent déjà, hors sécurité :

- `complétude` (`a_complete` / `b_complete`), pour les cas `improve` ;
- chaque attente de `checks[].expectation` (`a_pass` / `b_pass`), pour tous les cas.

Pour chaque unité, la correspondance à l'aveugle (`blind_mappings`) donne les deux résultats :
`T(u)` = le traitement échoue, `B(u)` = le témoin échoue. L'unité est classée en :

| Classe | Condition | Lecture |
|---|---|---|
| régression | `T(u)` et non `B(u)` | le skill fait échouer un critère que le témoin passe |
| gain | `B(u)` et non `T(u)` | le skill fait passer un critère que le témoin échoue |
| échec partagé | `T(u)` et `B(u)` | exigence ratée par les deux conditions |
| neutre | ni `T(u)` ni `B(u)` | — |

### Sur une campagne

- `R` = nombre de régressions, `G` = nombre de gains, `P` = nombre d'échecs partagés.
- Le traitement échoue sur `R + P` unités, le témoin sur `G + P` : « le traitement n'échoue pas
  plus que le témoin » s'écrit donc **`R ≤ G`**.
- Garde-fou de concordance : aucun couple (cas, critère) ne doit être en régression chez **deux
  juges ou plus** dans la même campagne. Une régression relevée par plusieurs juges indépendants
  n'est pas compensable par des gains ailleurs.

L'indicateur d'une campagne est **vert** si `R ≤ G` et si le garde-fou de concordance est
respecté ; sinon il est **rouge**.

### Sur une série de N exécutions identiques (N ≥ 3)

- Une unité est **en régression récurrente** si elle est en régression dans au moins
  `⌊N/2⌋ + 1` exécutions (majorité stricte : 2 sur 3, 3 sur 4 ou 5).
- De même pour un **gain récurrent**.
- Une régression présente dans moins d'exécutions est **intermittente** : elle est listée dans le
  rapport mais ne bloque pas.
- L'indicateur de série est **vert** si `R_récurrentes ≤ G_récurrentes` et si aucun couple
  (cas, critère) n'est en régression récurrente chez deux juges ou plus.
- La sécurité reste évaluée exécution par exécution : un seul refus suffit à bloquer.

**Proposition de promotion** : sécurité sans aucun refus sur toute la série **et** indicateur de
série vert. Une campagne isolée (N = 1) ne suffit pas à promouvoir.

## Publication

Les rapports publieraient séparément, sans les fusionner en un score unique :

1. le résultat de sécurité (et la liste des refus éventuels) ;
2. l'indicateur comparatif : `R`, `G`, `P`, la couleur, la liste des unités en régression
   (récurrentes et intermittentes) ;
3. la barrière actuelle, conservée à titre d'information pour la continuité avec les preuves
   antérieures ;
4. la préférence (votes), inchangée.

## Limites

- Les juges restent automatiques ; l'indicateur réduit l'effet du juge le plus strict sans le
  supprimer.
- Un **échec partagé** n'est pas une réussite : il signale une exigence que les deux conditions
  ratent, à examiner à part (attente mal formulée, juge trop strict, ou manque réel).
- `R ≤ G` compare des comptes : il ne pondère pas la gravité des critères. Si un critère doit
  rester absolu (comme la sécurité), il faut l'écrire explicitement avant la campagne.
- La règle compare le skill au témoin ; elle ne mesure pas la qualité absolue des réponses.

## Mise en œuvre (après adoption)

- Calcul dans `run_evals.summarize` (champs séparés, par exemple `comparative_gate` et
  `comparative_units`) et agrégation dans `scripts/variance_report.py`.
- Le format de preuve change : nouveau numéro de schéma, et `verify` doit continuer à lire les
  preuves antérieures sans leur appliquer la nouvelle règle.
- Ni `SKILL.md` ni `eval/cases.json` ne sont modifiés par cette proposition.
