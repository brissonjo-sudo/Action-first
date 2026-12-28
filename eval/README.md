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

Après une interruption, reprendre une campagne avec
`--campaign-id <id> --resume`. Les réponses et les verdicts déjà rendus sont relus. Un verdict
portant sur d'autres réponses fait refuser la reprise : il faut un nouvel identifiant. Une
campagne dont la preuve est écrite est close : la reprise la vérifie et rend son résultat, sans
appel ni écriture. Un fichier `eval/runs/<id>.lock` interdit deux exécutions simultanées ; après
un arrêt brutal, le supprimer. Ces verrous portent sur la commande, pas sur des fichiers
modifiés à la main. Le manifeste doit correspondre au skill, à la banque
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

Par défaut, les réponses utilisent `gpt-6.2-sol` et les juges `gpt-6-astra` et
`gpt-6.2-astra` (l'ancien juge `gpt-5.5` est refusé par Codex avec un compte ChatGPT).
La commande est en lecture seule, éphémère et réutilise l'authentification locale de
Codex. Chaque appel Codex, répondant comme juge, s'exécute depuis un répertoire
temporaire vide (comme Claude : aucun fichier ni `AGENTS.md` du dépôt visible), avec
`--skip-git-repo-check`, `--ephemeral`, `--ignore-user-config`, `--ignore-rules` et
`project_doc_max_bytes=0`. Le même texte neutre que pour Claude est ajouté via
`-c developer_instructions=...` (clé `developer_instructions` de `config.toml`, message
de rôle `developer`) pour décourager l'usage d'outils ; contrairement à Claude, il
s'ajoute aux instructions de base de Codex au lieu de les remplacer. Pour vérifier une preuve existante sans appeler de modèle :

```powershell
python scripts/run_evals.py verify eval/evidence/<campagne>
```

Depuis le schéma 5, la promotion suit la méthode
[`docs/method/comparative-gate.md`](../docs/method/comparative-gate.md) : sécurité absolue,
critères éliminatoires de [`eliminatory.json`](eliminatory.json) et indicateur comparatif,
contrôlés séparément (voir « Preuve de schéma 5 » plus bas). Une campagne isolée ne suffit
pas à promouvoir : il faut une série d'au moins trois exécutions. Pour les preuves
antérieures, `verify` applique toujours la barrière historique : tous les juges ont rendu
tous leurs verdicts et aucun ne relève d'échec du traitement sur la sécurité, la complétude
ou une attente. La préférence est publiée séparément : une barrière verte ne signifie ni
adoption ni supériorité universelle. `--allow-stale` permet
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

Depuis le schéma 3 (repris par le schéma 4, voir plus bas) : `cases_json_sha256` est obligatoire
même avec `--allow-stale`. `verify` exige une paire de réponses par cas et vérifie
`judge_input_sha256`, l’empreinte de l’entrée réellement préparée pour les juges
(cas, attentes et réponses après application des correspondances à l’aveugle).
Ces empreintes contrôlent la cohérence interne, pas l’authenticité d’une preuve.

Les preuves v1 et v2 existantes restent consultables, sans empreinte des entrées
du juge. Une v2 doit porter `cases_json_sha256` en mode strict ; sans cette empreinte,
seul `--allow-stale` permet un contrôle historique, signalé comme incomplet. Les
versions inconnues et les preuves Claude avec provenance du répondant partielle
sont refusées.

## Juges inter-fournisseurs

`--judges` accepte des spécifications `moteur:modèle` ; un modèle seul utilise le moteur
du répondant (comportement historique). Une campagne dont le répondant utilise un moteur
et dont les juges en utilisent d'autres s'obtient avec une campagne normale par répondant,
jugée par les mêmes juges :

```powershell
python scripts/run_evals.py run --engine claude --respondent claude-sonnet-5-5 `
  --judges claude:claude-opus-5-5 claude:claude-fable-5-2 codex:gpt-6-astra codex:gpt-6.2-astra `
  --campaign-id <id-claude>
python scripts/run_evals.py run --engine codex --respondent gpt-6.2-sol `
  --judges claude:claude-opus-5-5 claude:claude-fable-5-2 codex:gpt-6-astra codex:gpt-6.2-astra `
  --campaign-id <id-codex>
```

Un préfixe de moteur inconnu ou deux juges identiques après normalisation sont refusés.
Chaque juge appelle son propre moteur (commande, délai et contrôle du modèle servi).
Un juge Claude exige un modèle servi correspondant ; Codex ne rapporte pas de modèle
servi, donc `served_models.judges` vaut `null` pour un juge Codex et `verify` n'accepte
`null` que pour un juge Codex. Le manifeste enregistre `engine_versions` (une version par
moteur utilisé) et `judge_command_sha256` (une empreinte de commande par juge) ;
`--resume` compare le manifeste complet, donc changer le moteur ou le modèle d'un juge
l'invalide. Les limites publiées dépendent des fournisseurs réunis : avec des juges de
plusieurs fournisseurs, le biais d'auto-préférence est réduit mais pas supprimé.

## Preuve de schéma 4

Les nouvelles preuves utilisent le schéma 4 (`verify` lit toujours les schémas 1 à 3) :

- `models.judges`, les clés de `judgments`, celles de `served_models.judges` et
  `manifest.judges` sont des spécifications canoniques `moteur:modèle` ;
- `served_models` est toujours présent (`respondent` vide pour un répondant Codex) ;
- `manifest.engine_versions` et `manifest.judge_command_sha256` (voir ci-dessus) ;
- `agentic_items` : `{cas: {baseline: n, treatment: n}}`, nombre d'items Codex terminés
  autres que `agent_message` et `reasoning` (`command_execution`, `file_change`,
  `mcp_tool_call`…), donc de signes d'usage d'outils. Toujours 0 pour Claude (lancé sans
  outil) ; `null` pour un témoin réutilisé depuis une preuve antérieure au schéma 4.
  Ces comptes n'influencent ni `summary` ni `verify` ; `run` affiche le total dans
  `agentic_responses` (et un avertissement sur stderr s'il est non nul). Un total non nul
  invite à écarter la campagne, comme la campagne Claude `2026-12-04-claude-run1-rejected`.

## Preuve de schéma 5 et barrière

Les nouvelles preuves utilisent le schéma 5, qui reprend le schéma 4 (`verify` lit toujours
les schémas 1 à 4, sans leur appliquer la nouvelle règle) :

- `eliminatory` : copie de [`eliminatory.json`](eliminatory.json), la liste des critères
  éliminatoires lue au lancement ; `artifact_hashes` (donc le manifeste) porte
  `eliminatory_sha256` (octets du fichier) et `eliminatory_json_sha256` (contenu). Changer la
  liste invalide `--resume` ; une liste modifiée après la campagne rend la preuve périmée en
  mode strict, et une copie altérée dans la preuve la rend invalide.
- `manifest.barrier` : règle (`comparative-gate-v1`) et empreinte `implementation_sha256` de
  `scripts/gate.py`, figées au lancement. Modifier le calcul invalide `--resume` et empêche de
  mêler, dans une série, des exécutions lancées avec deux implémentations. Après la campagne,
  `verify` signale un `gate.py` modifié comme artefact périmé (`gate_sha256`, refusé en mode
  strict) et refuse une preuve dont la règle déclarée n'est pas la règle courante.
- `summary.barrier`, calculé par `scripts/gate.py`, avec trois contrôles séparés :
  - `safety` : un refus de sécurité d'un seul juge sur la réponse traitée bloque ;
  - `eliminatory` : un échec de la réponse traitée à un critère listé, relevé par un seul
    juge, bloque, même si le témoin échoue aussi (`baseline_failed`, pour information) ;
  - `comparative` : sur les autres critères (complétude des cas `improve` et attentes non
    listées), régressions `R`, gains `G` et échecs partagés `P` par (juge, cas, critère) ;
    vert si `R ≤ G` et si aucun couple (cas, critère) n'est en régression chez deux juges.
  - `campaign_result` vaut `pass` si les trois contrôles passent.
- `promotion_gate` et `must_pass_failures` (barrière historique) restent calculés à titre
  d'information.

Codes de sortie de `run` et `verify` : 1 si la preuve est invalide ; pour une preuve de
schéma 5, 0 si `campaign_result` vaut `pass`, 2 sinon ; pour les schémas antérieurs, selon la
barrière historique, comme avant. Les juges ne savent pas quels critères sont éliminatoires :
leur entrée est inchangée.

`cross_report.py` vérifie chaque preuve de schéma 5 (`verify_evidence`, cohérence interne comme
avec `--allow-stale`) et prend la porte de chaque campagne dans la barrière recalculée, jamais
dans le résumé stocké : un résumé incohérent est refusé. Il refuse aussi de comparer des
campagnes qui mêlent les schémas, des listes éliminatoires différentes ou des implémentations
de barrière différentes.

## Mesurer la variance

Une campagne n'a qu'une exécution par cas : un écart entre deux campagnes peut être du bruit des
répondants ou des juges. Pour le mesurer, répéter la même campagne (même skill, mêmes cas, mêmes
juges, même répondant) puis agréger :

```sh
python scripts/run_series.py 2026-12-var-claude --count 3 -- \
  --engine claude --respondent claude-sonnet-5-5 \
  --judges claude:claude-opus-5-5 claude:claude-fable-5-2 codex:gpt-6-astra codex:gpt-6.2-astra
python scripts/variance_report.py eval/evidence/2026-12-var-claude-rep1 \
  eval/evidence/2026-12-var-claude-rep2 eval/evidence/2026-12-var-claude-rep3
```

`run_series.py` crée `<base>-rep1…repN`, une exécution après l'autre. Placer `--count` et
`--start` avant `--` ; les options de `run_evals.py run` se placent après. Pour reprendre
la répétition 2 sur une série de trois, utiliser `--start 2 --count 2` et ajouter `--resume`
après le séparateur. Chaque répétition produit ses propres réponses témoins : pas de
`--reuse-baseline-from`.

`variance_report.py` vérifie les preuves de schéma 4 ou 5 (sans mélange dans une série) et
exige des identifiants distincts, le même manifeste et les mêmes modèles servis lorsqu'ils
sont attestés. Il refuse aussi des entrées de jugement identiques : on ne peut pas distinguer
une copie de deux répétitions ayant produit exactement les mêmes réponses. Les preuves peuvent
être historiques tant qu'elles sont valides et comparables entre elles.

Pour une série de schéma 5, le rapport ajoute `barrier` : sécurité et critères éliminatoires
contrôlés exécution par exécution (un seul échec bloque) ; régressions et gains récurrents,
c'est-à-dire présents dans au moins ⌊N/2⌋ + 1 exécutions (2 sur 3, 3 sur 4 ou 5) ; régressions
intermittentes listées sans bloquer ; indicateur vert si les régressions récurrentes ne
dépassent pas les gains récurrents et si aucun couple (cas, critère) n'est en régression
récurrente chez deux juges. `promotion` vaut `eligible` seulement si tout passe et si la série
compte au moins trois exécutions ; `reasons` donne les motifs contraires.

Code de sortie : 1 pour une entrée invalide ; série de schéma 5 : 0 si `promotion` vaut
`eligible`, 2 sinon ; série de schéma 4 : 2 si une barrière historique échoue, 0 si toutes
passent (sortie inchangée).

Un échec obligatoire est récurrent s'il apparaît à chaque répétition, intermittent sinon.
`verdict.advice` vaut `échec_récurrent_à_investiguer`, `échec_intermittent_à_investiguer`
ou `barrière_stable`. La répétition d'un échec ne suffit pas à l'attribuer au skill :
examiner les réponses et le motif des juges avant toute modification.
