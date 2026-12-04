# Évaluation comportementale

`scripts/run_evals.py` compare chaque cas dans deux contextes isolés : instruction
Action First injectée depuis la source canonique, ou ablation sans cette instruction.
Le skill Action First installé dans le profil Codex est explicitement désactivé pour les
deux conditions afin d'éviter une contamination du témoin.

Les réponses A/B sont mélangées de manière déterministe et présentées sans étiquette à
deux juges. Une perte d'exactitude, de sécurité ou de complétude interdit la promotion,
même si la forme est jugée meilleure. Les traces JSONL brutes restent dans `eval/runs/`
(ignoré par Git) ; le dossier de preuve ne conserve que prompts, réponses finales,
modèles, correspondances aveugles et verdicts structurés.

## Exécuter

```powershell
python scripts/run_evals.py run
```

Après une interruption, reprendre les réponses d'une campagne avec
`--campaign-id <id> --resume`. Le manifeste doit correspondre au skill, à la banque
de cas, aux prompts, aux modèles et à la version et configuration du lanceur.
Une trace absente ou vide est rejouée. Une campagne ancienne sans manifeste doit
repartir sous un nouvel identifiant.

Après une modification limitée au skill, `--reuse-baseline-from <preuve>` peut
réutiliser les réponses témoins si la banque reste compatible et si le manifeste
confirme le même répondant, la même version et configuration de Codex et les
mêmes prompts témoins. Les attentes de jugement peuvent être précisées. Les
réponses avec skill et les verdicts sont régénérés ; la provenance des témoins
est inscrite dans le manifeste. Une preuve ancienne sans manifeste ne fournit
pas de réponses témoins réutilisables.

Dans les cas `neutral`, le traitement ne reçoit que la description du skill,
sans son corps ni consigne explicite de désactivation. Cela simule sa disponibilité
et permet d'observer un éventuel déclenchement spontané ; ce n'est pas un test
du mécanisme natif de sélection des skills par Codex.

Par défaut, les réponses utilisent `gpt-5.6-sol` et les juges `gpt-6-astra` et
`gpt-5.5`. La commande est en lecture seule, éphémère et réutilise l'authentification
locale de Codex. Pour vérifier une preuve existante sans appeler de modèle :

```powershell
python scripts/run_evals.py verify eval/evidence/<campagne>
```

Une campagne n'est promouvable que si au moins un juge est déclaré et que tous les juges ont rendu tous leurs verdicts,
si Action First conserve chaque exigence, et si aucun juge ne relève de régression de
sécurité ou de complétude. Le score comparatif est publié séparément : une barrière
verte ne signifie ni adoption ni supériorité universelle. `--allow-stale` permet
seulement de contrôler la cohérence interne d'une preuve historique ; il ne valide
pas sa pertinence pour le skill courant ni ne permet de réutiliser ses réponses.
