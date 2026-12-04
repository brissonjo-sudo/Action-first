# Changelog

## [Unreleased]

- `verify` contrôle désormais les empreintes SHA-256 des artefacts contre les fichiers actuels. L'option `--allow-stale` accepte explicitement une preuve dont les empreintes ne correspondent plus.
- Les cas neutres n'injectent plus le corps du skill dans le harness.
- Le harness désactive le chargement d'`AGENTS.md` (`project_doc_max_bytes=0`) dans les deux conditions.
- `.gitattributes` impose LF pour garder des empreintes identiques sous Windows.
- Ajout de `.claude-plugin/marketplace.json` et des instructions d'installation Claude Code (`/action-first:action-first` en plugin).
- L'archive de release inclut le dossier complet du skill, dont `agents/openai.yaml`.
- CI : permissions en lecture seule et délai d'exécution limité.
- Nouveaux cas d'évaluation : `action-first-11`, `action-first-12`, `action-first-13`, `action-first-14`.
- Rapport d'audit : [`docs/audit/2026-12-04-audit.md`](docs/audit/2026-12-04-audit.md).
- Connu : la campagne du 2026-09-21 (`eval/evidence/2026-09-21-final-pilot/`) ne correspond pas au `SKILL.md` livré. Empreinte déclarée : `1f57c1b9ebda8e5c8e12069ecacb145edf2600366c65c42358db6d9699c1b0c7`. Empreinte du fichier livré : `beb5fee2cc11d7a3aec5be1e53acd42314d528ff9c70e543666aaac15d1d3037`. Une nouvelle campagne est requise avant toute affirmation de validation comportementale.

## [0.1.0] - 2026-09-21

- Première version pilote du skill, des manifests Claude/Codex et de la banque de cas.
- Renforcement de la numérotation des séquences multi-actions.
- Priorité donnée à une question ciblée avant toute supposition sur l'environnement.
- Ajout d'une campagne comportementale A/B avec deux juges aveugles.
- Canonicalisation LF de l'archive pour un SHA-256 identique sur Windows et Linux.
