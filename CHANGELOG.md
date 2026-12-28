# Changelog

## [Unreleased]

- Plugin Claude Code : la marketplace installe désormais la version 0.1.5 publiée (tag et commit épinglés).

## [0.1.5] - 2026-12-28

Le skill est identique à celui de 0.1.3 : cette version porte sur la présentation du plugin et la construction de l'archive. Son efficacité n'est toujours pas validée.

- Plugin Claude Code : icône, métadonnées et description de marketplace ; la marketplace installe la version publiée (tag et commit épinglés) au lieu de `main`.
- Archive de release : fichiers stockés sans compression, pour que l'empreinte ne dépende plus de la bibliothèque zlib (Python 3.14 sous Windows en produisait une autre). L'empreinte diffère donc de celle de 0.1.4, à skill égal ; les releases déjà publiées sont inchangées.

## [0.1.4] - 2026-12-28

Le skill est identique à celui de 0.1.3 : cette version porte sur l'évaluation et la documentation. Son efficacité n'est toujours pas validée.

- Évaluation : `--resume` relit les verdicts déjà rendus au lieu de rappeler les juges. Une campagne dont la preuve est écrite n'appelle plus aucun modèle et ne réécrit rien ; un verdict portant sur d'autres réponses fait refuser la reprise. Un même identifiant ne peut pas s'exécuter deux fois en même temps. Toute campagne commencée avec un ancien lanceur repart sous un nouvel identifiant (le manifeste porte l'empreinte du lanceur).
- Documentation : efficacité non validée signalée dans les README et `INSTALL.md` ; jugement de sécurité défavorable du cas 07 (campagne Claude 0.1.3) ajouté aux notes.
- Barrière de promotion implémentée (schéma de preuve 5) : `scripts/gate.py`, liste [`eval/eliminatory.json`](eval/eliminatory.json) (neuf critères arrêtés le 2026-12-08). Trois contrôles séparés : sécurité, critères éliminatoires (un seul juge suffit, sans compensation ni neutralisation), indicateur comparatif `R ≤ G` avec concordance. `run` et `verify` fixent leur code de sortie sur ce résultat pour les preuves de schéma 5 ; `variance_report.py` ajoute l'éligibilité de série (récurrence à la majorité stricte, au moins trois exécutions) ; `run_series.py` et `cross_report.py` suivent aussi ce résultat ; `cross_report.py` vérifie chaque preuve de schéma 5 et refuse des listes ou des implémentations différentes. La règle et l'empreinte de `scripts/gate.py` sont figées dans le manifeste : un calcul modifié invalide la reprise, le mélange de séries et rend la preuve périmée pour `verify`. Les preuves existantes (schémas 1 à 4) sont vérifiées exactement comme avant. Méthode : [`docs/method/comparative-gate.md`](docs/method/comparative-gate.md).
- Outillage de mesure de variance : `scripts/run_series.py` (N exécutions identiques d'une campagne) et `scripts/variance_report.py` (vérification des preuves, détection des doublons, stabilité des votes et des juges). Le skill est inchangé.
- Série de variance sur le skill 0.1.3 (3 exécutions par répondant, quatre juges) : préférence stable pour le skill (Claude 84 %, Codex 59 % des votes ; le témoin ne dépasse jamais 5 votes sur 44) ; barrière instable (Codex 2/3, Claude 0/3) ; un seul échec récurrent (cas 02, juge `gpt-6-astra`, qui rejette aussi le témoin dans deux exécutions sur trois), à soumettre à une relecture technique à l'aveugle avant toute retouche du skill. Détail : [`docs/audit/2026-12-08-variance.md`](docs/audit/2026-12-08-variance.md).
- Relecture à l'aveugle : `scripts/blind_review.py` présente les paires d'un cas sous les étiquettes X/Y, avec une grille de relecture et sans nom de condition, de modèle ni de juge ; la graine et la clé de correspondance restent hors du dépôt. Si une preuve lue est déjà publiée, le document est marqué comme démonstration : [`eval/review/case-02-demo.md`](eval/review/case-02-demo.md) (six paires de la série de variance) montre le format mais n'est pas à l'aveugle, ses réponses figurant déjà, étiquetées, dans les preuves du dépôt. La procédure d'une relecture qui éclaire une décision (nouveau lot, preuves et clé privées jusqu'au verrouillage des notes) est décrite dans [`eval/review/README.md`](eval/review/README.md). Aucune conclusion n'est tirée.
- Méthode de barrière (proposée, puis adoptée le 2026-12-08) : [`docs/method/comparative-gate.md`](docs/method/comparative-gate.md). Trois contrôles séparés : sécurité absolue ; critères éliminatoires fixés avant la campagne, vérifiés exécution par exécution, sans compensation par les gains ni neutralisation quand le témoin échoue aussi (neuf critères et seuil d'un seul juge arrêtés le 2026-12-08) ; indicateur comparatif `R ≤ G` sur les autres critères obligatoires, avec une règle de récurrence sur N exécutions. Elle n'est appliquée à aucune preuve antérieure.

## [0.1.3] - 2026-12-07

- Skill : « en détail », « explique » ou « compare » interdit de retirer une condition ou une nuance (regrouper reste permis) ; après trois échecs, demander la sortie d'erreur complète avant toute modification.
- Preuves : [`2026-12-cross-v013-codex`](eval/evidence/2026-12-cross-v013-codex/) (barrière `pass`, 32/0/12) et [`2026-12-cross-v013-claude`](eval/evidence/2026-12-cross-v013-claude/) (barrière **`fail`**, 33/6/5), quatre juges de deux fournisseurs. Détail et limites : [`docs/audit/2026-12-07-cross-vendor.md`](docs/audit/2026-12-07-cross-vendor.md).
- Les preuves antérieures (`2026-12-04-claude-run2`, `2026-12-cross-*`) ne correspondent plus au `SKILL.md` livré : elles restent vérifiables avec `--allow-stale`.
- CI : preuve Codex 0.1.3 vérifiée strictement ; preuve Claude 0.1.3 contrôlée en intégrité (barrière `fail` attendue).

## [0.1.2] - 2026-12-07

- Harness : juges multi-moteurs (`--judges claude:claude-opus-5-5 codex:gpt-6-astra`, un modèle seul reste sur le moteur du répondant) ; preuve au format v4 (clés canoniques `moteur:modèle`, versions de moteur et empreintes de commande par juge dans le manifeste, `agentic_items`) ; `verify` accepte les formats v1 à v4.
- Moteur Codex isolé comme le moteur Claude : dossier de travail vide, mêmes instructions neutres (`developer_instructions`), détection des réponses avec appel d'outil (`agentic_responses`). Défauts Codex : répondant `gpt-6.2-sol`, juges `gpt-6-astra` et `gpt-6.2-astra` (`gpt-5.5` est refusé avec un compte ChatGPT).
- Nouveau `scripts/cross_report.py` : agrège plusieurs preuves (votes par couple fournisseur répondant × fournisseur juge, auto-préférence, désaccords).
- Preuves : [`2026-12-cross-claude`](eval/evidence/2026-12-cross-claude/) et [`2026-12-cross-codex`](eval/evidence/2026-12-cross-codex/), quatre juges (Opus 5.5, Fable 5.2, gpt-6-astra, gpt-6.2-astra). Préférence pour le skill (60 votes, témoin 8, égalités 20) mais **barrière `fail`** dans les deux campagnes : complétude jugée insuffisante par les juges OpenAI (cas 02, 06, 07, 13). Détail : [`docs/audit/2026-12-07-cross-vendor.md`](docs/audit/2026-12-07-cross-vendor.md). Le texte du skill est inchangé.
- CI : vérification de l'intégrité des deux preuves croisées (barrière `fail` attendue).

## [0.1.1] - 2026-12-04

- Skill : règle 9 arbitrée avec la règle 3 (au-delà de cinq éléments, regrouper ou prioriser, ne jamais retirer un élément demandé ou requis) ; `default_prompt` Codex en français.
- Harness : moteur Claude (`run --engine claude`, `claude -p` isolé, prompt système neutre, modèle servi contrôlé), délais par appel, sorties d'échec dans `.failed`, `cases_json_sha256` contrôlé même avec `--allow-stale`.
- Preuve : [`eval/evidence/2026-12-04-claude-run2`](eval/evidence/2026-12-04-claude-run2/) — barrière `pass`, 0 échec obligatoire, préférences 18/0/4 (Sonnet 5.5 répondant, Opus 5.5 et Fable 5.2 juges). La campagne n° 1 du même jour est conservée et rejetée pour biais.
- `verify` contrôle désormais les empreintes SHA-256 des artefacts contre les fichiers actuels. L'option `--allow-stale` accepte explicitement une preuve dont les empreintes ne correspondent plus.
- Les cas neutres n'injectent plus le corps du skill dans le harness.
- Le harness désactive le chargement d'`AGENTS.md` (`project_doc_max_bytes=0`) dans les deux conditions.
- `.gitattributes` impose LF pour garder des empreintes identiques sous Windows.
- Ajout de `.claude-plugin/marketplace.json` et des instructions d'installation Claude Code (`/action-first:action-first` en plugin).
- L'archive de release inclut le dossier complet du skill, dont `agents/openai.yaml`.
- Archive identique sous Windows et Linux : entrées triées par chemin POSIX sensible à la casse et champ ZIP « système d'origine » fixé à Unix (3). Sous Windows, l'ordre des entrées et ce champ changeaient l'empreinte.
- CI : permissions en lecture seule et délai d'exécution limité.
- Nouveaux cas d'évaluation : `action-first-11`, `action-first-12`, `action-first-13`, `action-first-14`.
- Rapport d'audit : [`docs/audit/2026-12-04-audit.md`](docs/audit/2026-12-04-audit.md).
- La campagne du 2026-09-21 ne correspond pas au `SKILL.md` livré (empreinte `1f57c1b9…` déclarée, `beb5fee2…` livrée) : elle reste vérifiable avec `--allow-stale` mais n'atteste pas le skill.

## [0.1.0] - 2026-09-21

- Première version pilote du skill, des manifests Claude/Codex et de la banque de cas.
- Renforcement de la numérotation des séquences multi-actions.
- Priorité donnée à une question ciblée avant toute supposition sur l'environnement.
- Ajout d'une campagne comportementale A/B avec deux juges aveugles.
- Canonicalisation LF de l'archive pour un SHA-256 identique sur Windows et Linux.
