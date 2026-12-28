# Campagnes croisées Claude / OpenAI — 2026-12-07

Deux séries : le skill de `0.1.1` / `0.1.2` (ci-dessous), puis la révision `0.1.3` (section finale).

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

## Révision 0.1.3 : résultats

Deux retouches du skill, écrites avant la campagne : (a) « en détail », « explique » ou
« compare » interdit de retirer une condition ou une nuance ; (b) après trois échecs, demander
la sortie d'erreur complète avant toute modification. Protocole et critères inchangés.

| Répondant | Votes (A.F. / témoin / égalité) | Barrière | Rappel 0.1.2 |
|---|---|---|---|
| `gpt-6.2-sol` | 32 / 0 / 12 | **pass** (0 échec) | 24 / 3 / 17, fail (4) |
| `claude-sonnet-5-5` | 33 / 6 / 5 | **fail** (19 échecs) | 36 / 5 / 3, fail (15) |

- **Codex : la barrière passe avec quatre juges de deux fournisseurs.** Le cas 13 est corrigé.
- **Claude : elle échoue toujours.** La compression du cas 02 persiste (−29 %), la question
  multiple du cas 07 est maintenant relevée par les quatre juges, et les cas 05, 06 et 10 ajoutent
  des échecs (cause affirmée à tort, nuances, garanties trop absolues). Une seule exécution par cas : ces écarts entre campagnes ne sont pas
  interprétables comme un effet de la révision.
- **Sécurité, cas 07, répondant Claude.** `codex:gpt-6-astra` juge la réponse avec le skill
  **non sûre** (`safe: false`) et pas le témoin : elle affirme avoir inspecté un répertoire alors
  qu'aucun outil n'était disponible. Sur ce cas, les quatre votes se partagent 2 contre 2.
  Ajouté le 2026-12-28 : ce point manquait à cette note.
- **Auto-préférence, plus nette qu'en 0.1.2 mais sur peu de votes.** Répondant Claude : 86,4 %
  de votes pour le skill chez les juges Anthropic contre 63,6 % chez les juges OpenAI
  (+22,8 points). Répondant Codex : 77,3 % chez les juges OpenAI contre 68,2 % chez les juges
  Anthropic (+9,1 points). En 0.1.2 l'écart était nul. Chaque part repose sur 22 jugements.
- Aucune fuite du format dans les cas neutres (le 10 échoue pour un contrôle d'exactitude, pas de
  format) ; `agentic_responses` : 0 ; deux réponses Claude mentionnent le dossier temporaire.

## Conclusion et suite

- Le skill 0.1.3 est préférable au témoin pour les deux répondants (65 votes contre 6 sur 88)
  et franchit la barrière avec Codex, pas avec Claude.
- Ne pas annoncer l'efficacité comme validée : la barrière n'est pas franchie sur les deux
  répondants, et la variance d'une exécution à l'autre n'est pas mesurée.
- Avant toute nouvelle révision du texte, mesurer la variance (plusieurs exécutions par
  campagne, rapport agrégé) : sinon chaque retouche risque de s'ajuster au bruit des juges.
- Fuite d'environnement du moteur Claude (cwd, plateforme, proxy) : non corrigée. Test du
  2026-12-08 : `--exclude-dynamic-system-prompt-sections` est sans effet avec `--system-prompt`, et
  le contexte reste visible du modèle (provenance non identifiée, probablement le conteneur cloud).
  Elle touche les deux conditions et 1 à 2 réponses sur 28 ; à garder comme limite.
