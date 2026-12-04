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
confirme le même répondant, le même moteur, la même version et configuration et les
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

## Moteur Claude

```powershell
python scripts/run_evals.py run --engine claude --campaign-id <id>
```

Le moteur Claude utilise la CLI Claude Code en mode `-p`, prompt par stdin, sortie
`--output-format json`, dans un répertoire temporaire vide (aucun `CLAUDE.md` ni
`AGENTS.md` du dépôt visible). L'isolation repose sur `--tools ""`, `--strict-mcp-config`,
`--disable-slash-commands`, `--no-session-persistence` et `--setting-sources ""` ; les
juges reçoivent le schéma via `--json-schema`. Sans `--respondent` ni `--judges`, les
défauts sont `claude-sonnet-5-5` pour les réponses et `claude-opus-5-5` et
`claude-fable-5-2` pour les juges. Le modèle réellement servi est inscrit dans
`served_models` de la preuve. Utiliser un identifiant Claude complet, pas un alias
comme `sonnet` : le modèle servi doit correspondre exactement à cet identifiant
ou à la même version avec le suffixe de date AAAAMMJJ. Un appel dont le modèle est
absent, ambigu ou différent ne peut pas produire une trace réutilisable.

Une campagne uniquement Claude a un répondant et des juges du même fournisseur
(Anthropic) : biais d'auto-préférence possible, juges non humains. Les témoins ne sont
réutilisables qu'entre campagnes du même moteur. En cas d'échec d'un appel, la sortie
brute est écrite dans `<trace>.failed` et jamais relue par `--resume`. Une trace
existante invalide est mise de côté et l’appel est refait. Les témoins Claude ne
sont importés que si la provenance de leur modèle est complète et cohérente.

Limites d'isolation : elle repose sur `--setting-sources ""`, l'absence d'outils, de MCP
et de skills, et un répertoire temporaire vide. Un `~/.claude/CLAUDE.md` utilisateur ou
une mémoire pourrait malgré tout s'appliquer : lancer les campagnes depuis un
environnement qui n'en a pas. La preuve n'est pas signée : tous ses champs peuvent être
co-édités. Sous Windows, préférer le `claude.exe` natif : les shims `.cmd` de npm peuvent
altérer l'argument `--json-schema`. Chaque appel est borné par un délai (900 s pour une
réponse, 1800 s pour un juge) ; un dépassement écrit la sortie partielle dans `.failed`.

Les nouvelles preuves utilisent le schéma 3 : `cases_json_sha256` est obligatoire
même avec `--allow-stale`. `verify` exige une paire de réponses par cas et vérifie
`judge_input_sha256`, l’empreinte de l’entrée réellement préparée pour les juges
(cas, attentes et réponses après application des correspondances à l’aveugle).
Ces empreintes contrôlent la cohérence interne, pas l’authenticité d’une preuve.

Les preuves v1 et v2 existantes restent consultables, sans empreinte des entrées
du juge. Une v2 doit porter `cases_json_sha256` en mode strict ; sans cette empreinte,
seul `--allow-stale` permet un contrôle historique, signalé comme incomplet. Les
versions inconnues et les preuves Claude avec provenance du répondant partielle
sont refusées.
