# Changelog

## [Unreleased]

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
