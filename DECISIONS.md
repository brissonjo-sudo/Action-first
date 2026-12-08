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
- Les clés historiques `promotion_gate` et `must_pass_failures` restent calculées : les outils qui
  les lisent (`cross_report.py`, CI) continuent de fonctionner. Pour une preuve de schéma 5, les
  codes de sortie de `run` et `verify` suivent `summary.barrier.campaign_result`, et ceux de
  `variance_report.py` l'éligibilité de la série.
- Les preuves des schémas 1 à 4 sont vérifiées exactement comme avant : la nouvelle règle ne leur
  est pas appliquée.
- Les juges ne savent pas quels critères sont éliminatoires : leur entrée est inchangée.
