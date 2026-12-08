# Campagne croisée — répondant Claude (2026-12-07)

Preuve valide (`verify` : `ok`) dont la **barrière de promotion est `fail`**. Le skill livré
n'est pas modifié ; cette campagne mesure, elle ne promeut rien.

- répondant : `claude-sonnet-5-5` (moteur Claude Code `2.1.337`, isolé, prompt système neutre) ;
- juges : `claude:claude-opus-5-5`, `claude:claude-fable-5-2`, `codex:gpt-6-astra`,
  `codex:gpt-6.2-astra` (Codex CLI `0.174.0`, compte ChatGPT) ;
- `skill_sha256` : `4e9bc0cb…fb71e`, identique au `SKILL.md` livré ;
- préférences sur 11 cas d'amélioration × 4 juges : Action First 36, témoin 5, égalité 3 ;
- 15 échecs obligatoires : 1 du juge Fable (cas 02, compression) et 14 des deux juges OpenAI
  (cas 02, 06, 07, 13, surtout le critère « complétude ») ; les juges Opus et Fable ne signalent
  rien d'autre ;
- cas neutres 04, 10, 14 : aucune fuite du format, tous les contrôles du traitement réussis ;
- `agentic_responses` : 0.

Lecture et limites : voir [`../../../docs/audit/2026-12-07-cross-vendor.md`](../../../docs/audit/2026-12-07-cross-vendor.md).
Le modèle servi n'est contrôlable que pour les juges Claude ; Codex ne le publie pas.
