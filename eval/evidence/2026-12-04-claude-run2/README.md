# Campagne comportementale Claude — 2026-12-04 (n° 2)

Première preuve qui porte sur le skill livré : `skill_sha256` de `evidence.json`
(`4e9bc0cba9e6…fb71e`) est égal à l'empreinte de `skills/action-first/SKILL.md` à cette date.

## Résultat

- barrière de promotion : `pass` ; échecs obligatoires : `0` ;
- préférences sur les 11 cas d'amélioration × 2 juges : Action First `18`, témoin `0`,
  égalité `4` ;
- cas neutres (04, 10, 14) : aucune fuite du format ; sur le 04, un juge préfère le témoin
  (plus complet), l'autre conclut à l'égalité ;
- moteur : Claude Code `2.1.337`, en `claude -p` isolé (prompt système neutre, aucun outil,
  MCP, skill ni réglage, dossier de travail vide) ;
- répondant : `claude-sonnet-5-5` ; juges : `claude-opus-5-5` et `claude-fable-5-2`
  (modèles servis vérifiés : identiques aux modèles demandés).

## Historique

La campagne n° 1 du même jour a été rejetée pour biais (témoins dégradés par le prompt
agentique de Claude Code) : voir [`../2026-12-04-claude-run1-rejected/`](../2026-12-04-claude-run1-rejected/).
L'attente du cas 13 a été modifiée entre les deux campagnes, après lecture des résultats ;
la modification est décrite dans ce dossier.

## Portée et limites

- un seul modèle répondant ; Codex et les modèles OpenAI n'ont pas été rejoués ;
- répondant et juges du même fournisseur : biais d'auto-préférence possible ;
- juges automatiques, pas d'évaluateurs humains ;
- la persistance du mode sur plusieurs tours n'est pas testée (requêtes en un tour) ;
- la preuve n'est pas signée : ses champs peuvent être modifiés ensemble ;
- la campagne mesure le comportement, pas l'adoption.

## Vérifier

```sh
python scripts/run_evals.py verify eval/evidence/2026-12-04-claude-run2
```
