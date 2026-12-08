# Décisions structurantes

## 2026-12-08 : barrière de promotion à trois contrôles (schéma de preuve 5)

**Décision.** La promotion suit [`docs/method/comparative-gate.md`](docs/method/comparative-gate.md) :
sécurité absolue, critères éliminatoires, indicateur comparatif `R ≤ G` avec concordance, et
éligibilité seulement sur une série d'au moins trois exécutions.

**Arbitrages du responsable du dépôt**, arrêtés sans calcul préalable sur les preuves existantes :
- un seul juge, dans une seule exécution, suffit à bloquer sur un critère éliminatoire ;
- la liste retient neuf couples (cas, attente), dans [`eval/eliminatory.json`](eval/eliminatory.json).

**Choix d'implémentation.**
- La liste est un fichier séparé de `eval/cases.json`. Modifier la banque de cas aurait changé son
  empreinte et rendu périmées toutes les preuves existantes.
- La liste est copiée dans chaque preuve, et ses empreintes entrent dans le manifeste : elle est
  figée au lancement de la campagne.
- Le seuil d'un juge et la concordance à deux juges sont fixés dans le code, sans option, pour
  qu'un réglage ne puisse pas être ajusté après avoir vu les résultats.
- Les clés historiques `promotion_gate` et `must_pass_failures` restent calculées, à titre
  d'information. Pour une preuve de schéma 5, tous les outils décident sur la nouvelle règle :
  - `run` et `verify` : code de sortie selon `summary.barrier.campaign_result` ; une preuve peut
    donc sortir en 0 avec `promotion_gate` à `fail` (l'inverse est impossible : sans aucun échec
    du traitement, les trois contrôles passent) ;
  - `run_series.py` : cohérence entre code de sortie et résultat contrôlée selon le schéma ;
  - `variance_report.py` : code de sortie selon l'éligibilité de la série ;
  - `cross_report.py` : chaque preuve de schéma 5 est vérifiée et `campaign_result` vient de la
    barrière recalculée, jamais du résumé stocké ; `unanimous_pass` est fondé sur lui. Un
    rapport qui mêle les deux règles, des listes éliminatoires ou des implémentations de
    barrière différentes est refusé.
- Le calcul est figé comme la liste : le manifeste porte la règle et l'empreinte de
  `scripts/gate.py`. Un calcul modifié invalide `--resume`, interdit de mêler deux
  implémentations dans une série et, pour `verify`, rend la preuve périmée (`gate_sha256`). Un
  simple commentaire ajouté à `gate.py` suffit : le choix est volontaire, car seule l'empreinte
  du fichier entier garantit qu'aucun calcul n'a changé.
- Une liste éliminatoire vide est refusée : une banque de cas sans critère éliminatoire ne peut
  pas lancer de campagne. Le choix est volontaire, pour qu'une liste vidée par erreur ne passe pas
  inaperçue.
- Changer la liste invalide la reprise (`--resume`) d'une campagne commencée avant le changement,
  puisque ses empreintes entrent dans le manifeste.
- Les preuves des schémas 1 à 4 sont vérifiées exactement comme avant : la nouvelle règle ne leur
  est pas appliquée.
- Les juges ne savent pas quels critères sont éliminatoires : leur entrée est inchangée.
