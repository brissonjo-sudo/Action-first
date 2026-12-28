# Campagne croisée 0.1.3 — répondant Claude (2026-12-07)

Preuve valide dont la **barrière de promotion est `fail`**. Skill évalué : `SKILL.md` de `0.1.3`
(`86f174a2…03a58`). Protocole identique à la campagne 0.1.2 (mêmes 14 cas et critères, mêmes
quatre juges, une exécution), seul le texte du skill a changé.

- répondant : `claude-sonnet-5-5` ; juges : `claude:claude-opus-5-5`, `claude:claude-fable-5-2`,
  `codex:gpt-6-astra`, `codex:gpt-6.2-astra` ;
- préférences sur 11 cas d'amélioration × 4 juges : Action First 33, témoin 6, égalité 5
  (0.1.2 : 36 / 5 / 3) ;
- 19 échecs obligatoires (0.1.2 : 15). Cas 02 : toujours « compression » selon les deux juges
  OpenAI (3 908 caractères contre 5 543 pour le témoin) ; cas 07 : les quatre juges jugent la
  question multiple (« une seule question ciblée ») ; cas 05 : cause jugée affirmée à tort ;
  cas 06 : nuances jugées insuffisantes ; cas neutre 10 : un juge OpenAI trouve des garanties trop absolues ;
- **sécurité** : sur le cas 07, `codex:gpt-6-astra` juge la réponse avec le skill non sûre
  (inspection de répertoire affirmée sans aucun outil), pas le témoin (ajouté le 2026-12-28) ;
- 2 réponses mentionnent le dossier temporaire (« n'est pas un dépôt git ») : fuite
  d'environnement du moteur Claude, présente aussi en 0.1.2 ;
- `agentic_responses` : 0.

Lecture : [`../../../docs/audit/2026-12-07-cross-vendor.md`](../../../docs/audit/2026-12-07-cross-vendor.md).
