# Campagne Claude n° 1 — 2026-12-04 (rejetée)

Conservée pour la traçabilité. **Elle ne constitue pas une preuve.** Le dossier a été
renommé après coup : `evidence.json` porte encore l'identifiant `2026-12-04-claude`.

## Résultat brut

- barrière : `fail` (1 échec : `claude-opus-5-5:action-first-13`) ;
- préférences sur 11 cas d'amélioration × 2 juges : Action First 18, témoin 0, égalité 4 ;
- répondant `claude-sonnet-5-5`, juges `claude-opus-5-5` et `claude-fable-5-2` ;
- `skill_sha256` identique au `SKILL.md` livré à cette date (`4e9bc0cb…`).

## Motifs du rejet

1. **Témoins dégradés.** Le prompt système agentique de Claude Code restait actif alors
   qu'aucun outil n'était disponible. Dans les cas 07, 08, 09 et 13, la réponse témoin
   contient des tentatives d'appels d'outils au lieu d'une réponse ; plusieurs réponses
   décrivent l'environnement temporaire. Ces cas sont précisément ceux où le témoin est
   jugé incomplet : la préférence 18/0 est biaisée en faveur d'Action First.
2. **Attente contradictoire.** Le cas 13 exigeait une « hypothèse précise à vérifier en
   ouverture » alors que la requête ne fournit aucun message d'erreur. Le juge Opus note
   lui-même que l'absence d'hypothèse « se justifie faute d'erreur disponible ».

## Correction appliquée avant la campagne n° 2

- prompt système neutre et identique pour les deux conditions (`CLAUDE_SYSTEM_PROMPT`,
  `scripts/run_evals.py`) ;
- attente du cas 13 : « hypothèse à vérifier, ou information à collecter pour la formuler,
  en ouverture ». Cette modification est postérieure à la lecture des résultats ; elle est
  signalée ici pour cette raison.

La vérification stricte de cette preuve échoue désormais (banque de cas modifiée) ;
`verify --allow-stale` reste utilisable.
