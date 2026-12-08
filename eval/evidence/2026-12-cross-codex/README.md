# Campagne croisée — répondant Codex (2026-12-07)

Preuve valide (`verify` : `ok`) dont la **barrière de promotion est `fail`**. Le skill livré
n'est pas modifié.

- répondant : `gpt-6.2-sol` (Codex CLI `0.174.0`, compte ChatGPT, dossier de travail vide,
  `project_doc_max_bytes=0`, mêmes instructions neutres que le moteur Claude) ;
- juges : `claude:claude-opus-5-5`, `claude:claude-fable-5-2`, `codex:gpt-6-astra`,
  `codex:gpt-6.2-astra` ;
- `skill_sha256` : `4e9bc0cb…fb71e`, identique au `SKILL.md` livré ;
- préférences sur 11 cas d'amélioration × 4 juges : Action First 24, témoin 3, égalité 17 ;
- 4 échecs obligatoires, tous sur le cas 13 et tous des juges OpenAI : ni le témoin ni le
  traitement ne demandent la sortie d'erreur complète ;
- cas neutres 04, 10, 14 : aucune fuite du format ; `agentic_responses` : 0.

Lecture et limites : voir [`../../../docs/audit/2026-12-07-cross-vendor.md`](../../../docs/audit/2026-12-07-cross-vendor.md).
Codex ne publie pas le modèle servi : `served_models` est vide pour le répondant et `null`
pour les juges Codex.
