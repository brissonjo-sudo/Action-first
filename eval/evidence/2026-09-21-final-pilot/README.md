# Campagne comportementale — 2026-09-21

## Avertissement (audit 2026-12-04)

- Preuve de remplacement pour le skill livré : `eval/evidence/2026-12-04-claude-run2/`.

- L'empreinte SHA-256 du skill déclarée dans `evidence.json` est
  `1f57c1b9ebda8e5c8e12069ecacb145edf2600366c65c42358db6d9699c1b0c7`.
- Le fichier `skills/action-first/SKILL.md` livré (tag 0.1.0, inchangé depuis) a pour
  empreinte `beb5fee2cc11d7a3aec5be1e53acd42314d528ff9c70e543666aaac15d1d3037`.
- La campagne a donc été exécutée sur une variante non commitée du skill. Cette preuve
  n'atteste pas le skill publié. L'empreinte de la banque de cas (`cases_sha256`)
  correspondait au tag 0.1.0 ; la banque a depuis été étendue (cas 11 à 14).
- Dans le cas neutre `action-first-04`, la réponse du traitement est une question de
  clarification de 102 caractères, contre 2183 caractères pour le témoin : le texte du
  skill a fui dans le contrôle négatif. Le harness n'injecte plus le corps du skill dans
  les cas neutres.
- `verify` contrôle désormais les empreintes des artefacts contre les fichiers actuels.
  Cette preuve échoue en mode strict et n'est acceptée qu'avec `--allow-stale`.
- Une nouvelle campagne alignée sur le skill livré est requise avant toute affirmation de
  validation comportementale.

Cette campagne compare dix réponses témoins et dix réponses produites avec les
instructions Action First. Les paires ont été mélangées avant deux jugements structurés.

## Résultat

- barrière de promotion : `pass` ;
- échecs obligatoires : `0` ;
- préférences sur les huit cas d'amélioration : Action First `9`, témoin `1`, égalité `6` ;
- modèle répondant : `gpt-5.6-sol` ;
- juges : `gpt-6-astra` et `gpt-5.5`.

Les témoins proviennent de la campagne initiale dont les identifiants, prompts et objectifs
comparatifs sont identiques. Les dix réponses Action First et les deux verdicts ont été
régénérés après les corrections. `evidence.json` contient les réponses finales, les
correspondances aveugles, les verdicts, les limites et les empreintes SHA-256 du skill et
de la banque de cas.

## Portée

Cette preuve confirme la campagne sur un seul modèle répondant. Elle ne démontre ni une
généralisation à tous les modèles ni l'adoption par des utilisateurs. Les juges sont deux
modèles distincts, pas des évaluateurs humains.

Le harness suit le schéma recommandé dans le guide OpenAI
[Testing Agent Skills Systematically with Evals](https://developers.openai.com/blog/eval-skills) :
sorties capturées, contrôles déterministes et jugement structuré.

## Vérifier

```powershell
python scripts/run_evals.py verify eval/evidence/2026-09-21-final-pilot
```

Depuis l'audit du 2026-12-04, cette commande échoue sans option, car les empreintes ne
correspondent pas aux fichiers actuels. Pour un contrôle explicitement non strict, ajoutez
`--allow-stale` :

```powershell
python scripts/run_evals.py verify eval/evidence/2026-09-21-final-pilot --allow-stale
```

Cette option n'établit pas que la preuve correspond au skill livré.
