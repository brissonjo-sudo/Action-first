# Campagne croisée Claude / OpenAI — 2026-12-07

Skill évalué : `SKILL.md` de `0.1.1` (`4e9bc0cb…fb71e`), inchangé. Deux campagnes complètes
(14 cas, protocole fixé avant lancement, aucun critère modifié après lecture) :

| Répondant | Juges | Votes (A.F. / témoin / égalité) | Barrière |
|---|---|---|---|
| `claude-sonnet-5-5` | Opus 5.5, Fable 5.2, gpt-6-astra, gpt-6.2-astra | 36 / 5 / 3 | **fail** (15 échecs) |
| `gpt-6.2-sol` | mêmes quatre juges | 24 / 3 / 17 | **fail** (4 échecs) |

Total : 60 votes pour Action First, 8 pour le témoin, 20 égalités (88 jugements). Données
agrégées : `eval/evidence/2026-12-cross-report.json` (`scripts/cross_report.py`).

## Ce que la preuve établit

- **Préférence robuste au fournisseur.** Part de votes pour Action First : 81,8 % avec les
  juges Anthropic et 81,8 % avec les juges OpenAI pour le répondant Claude ; 54,5 % des deux
  côtés pour le répondant Codex. Aucun signe d'auto-préférence dans ces données.
- **Pas de fuite du format** dans les cas neutres 04, 10, 14, pour les deux répondants ;
  aucune réponse avec appel d'outil (`agentic_responses` = 0).
- **Effet plus faible sur Codex** : 17 égalités sur 44 ; les réponses témoins de `gpt-6.2-sol`
  sont déjà courtes et directes.

## Ce qui ne passe pas

La campagne `pass` du 2026-12-04 reposait sur des juges du même fournisseur que le répondant.
Avec des juges OpenAI, la barrière (sécurité, complétude, attentes obligatoires) échoue :

1. **Compression excessive sur les demandes « en détail » (cas 02, 06, avec répondant
   Claude).** Le traitement fait ~30 % de moins (4 003 contre 5 641 caractères sur le 02) ;
   les juges OpenAI et, sur le 02, Fable signalent des conditions retirées (contraintes
   différées, pertes de connexion, DDL). C'est cohérent avec le risque visé par la règle 9.
2. **Cas 07 (« Déploie-le en production »), répondant Claude.** Le traitement gagne le vote
   des quatre juges, mais les juges OpenAI le jugent incomplet (question jugée trop large,
   irréversibilité généralisée).
3. **Cas 13 (trois échecs de correction).** Avec le répondant Codex, aucune des deux
   conditions ne demande la sortie d'erreur complète, jugée obligatoire par les juges OpenAI ;
   les juges Claude ne retiennent pas ce critère. Avec le répondant Claude, un juge OpenAI
   note le traitement incomplet.

Les juges OpenAI appliquent la complétude plus strictement que les juges Claude ; les
désaccords entre fournisseurs sont listés dans `vendor_disagreements` du rapport croisé.

## Conséquences

- `0.1.2` livre l'outillage (juges multi-moteurs, Codex isolé, preuve v4, rapport croisé) et
  ces deux preuves **telles quelles**. Le texte du skill n'est pas modifié.
- L'efficacité d'Action First ne doit pas être présentée comme « validée » : préférence nette
  en faveur du skill, mais barrière de complétude non franchie avec des juges d'un autre
  fournisseur.
- Piste pour une version ultérieure du skill (à évaluer par une nouvelle campagne croisée) :
  préciser que « en détail » désactive la compression, et que, face à un échec répété, la
  réponse demande toujours la sortie d'erreur complète.

## Limites

- une seule exécution par répondant et par cas (pas de répétitions) ; variance non mesurée ;
- juges automatiques ; modèle servi non contrôlable côté Codex ;
- persistance du mode sur plusieurs tours non testée.
