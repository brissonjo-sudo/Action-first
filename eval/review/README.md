# Relectures humaines à l'aveugle

`scripts/blind_review.py` présente, pour un cas donné, les paires de réponses (témoin, traitement)
de plusieurs preuves sous les étiquettes X et Y, avec une grille de relecture. La correspondance
X/Y, la graine du tirage et la preuve source de chaque paire sont écrites dans une clé séparée, que
le script refuse d'écrire dans le dépôt.

## Démonstration ou relecture

Masquer les étiquettes ne suffit pas si les réponses sont déjà publiées avec leur condition : il
suffit de chercher une phrase dans `eval/evidence/` pour retrouver l'origine d'une réponse. Le
script en tient compte :

| Preuves lues | Mode (clé) | Document |
|---|---|---|
| au moins une suivie par git | `demonstration` | titre « Démonstration du format », avertissement en tête |
| aucune suivie par git | `decision` | titre « Relecture à l'aveugle » |

[`case-02-demo.md`](case-02-demo.md) est une **démonstration** : ses 12 réponses viennent des six
preuves publiées de la série de variance 0.1.3. Il montre le format et la grille ; il ne doit pas
servir à décider d'une promotion ni d'une retouche du skill.

## Procédure pour une relecture qui éclaire une décision

1. **Fixer avant la campagne** : le cas, la grille, le relecteur, et les critères éliminatoires
   éventuels (voir [`docs/method/comparative-gate.md`](../../docs/method/comparative-gate.md)).
2. **Produire un nouveau lot de réponses.** C'est une campagne d'évaluation réelle, qui consomme du
   quota : elle demande l'accord explicite du responsable du dépôt. `run_evals.py run` écrit la
   preuve dans `eval/evidence/<campagne>/`, à l'intérieur du dépôt : ce dossier ne doit être ni
   ajouté à git, ni poussé, ni partagé avant l'étape 6. Le plus sûr est de le déplacer hors du dépôt
   dès la fin de la campagne. Les traces de `eval/runs/<campagne>/` (ignorées par git) contiennent
   aussi les réponses étiquetées : elles restent privées de la même façon.
3. **Générer le dossier** avec une graine aléatoire, document et clé hors du dépôt :

   ```powershell
   python scripts/blind_review.py <preuves non publiées> --seed <graine aléatoire> --out <dossier hors dépôt>\relecture.md --key <dossier hors dépôt>\cle.json
   ```

   La sortie doit indiquer `"mode": "decision"`. Si elle indique `demonstration`, une preuve lue
   est déjà publiée : ne pas transmettre le document.
4. **Transmettre au relecteur le seul fichier X/Y**, sans la clé, sans les preuves, sans le nom de
   la campagne.
5. **Verrouiller les notes** avant toute ouverture de la clé : enregistrer la grille remplie et son
   empreinte (`Get-FileHash relecture-remplie.md -Algorithm SHA256`), par exemple en versionnant
   la grille remplie, qui ne révèle aucune origine.
6. **Ouvrir la clé seulement ensuite**, puis publier ensemble la preuve, la clé et la grille
   verrouillée. Vérifier que `document_sha256` de la clé correspond au document transmis.

Tant que l'étape 5 n'est pas faite, la preuve étiquetée et la clé restent privées.
