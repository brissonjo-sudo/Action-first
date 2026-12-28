# Installation

L'efficacité du skill n'est pas validée : voir « État de validation » dans le
[README](README.md#état-de-validation).

## Archive de release

Chaque release publie `action-first.zip` (dossier complet du skill, dont
`agents/openai.yaml`) et `SHA256SUMS`. Vérifier l'empreinte avant d'extraire :
`sha256sum -c SHA256SUMS`.

## Agent Skills

Copier `skills/action-first/` dans le répertoire de skills reconnu par l'agent, puis
démarrer une nouvelle session. L'installation doit être contrôlée avec une question de
vérification ; la seule présence du dossier ne prouve pas que les règles sont appliquées.

## Codex

Le skill s'invoque avec `$action-first`. Le fichier `agents/openai.yaml` interdit
l'activation implicite. Le manifest `.codex-plugin/plugin.json` est prêt pour un
catalogue ou une installation de plugin compatible.

## Claude Code

Installation comme plugin : `/plugin marketplace add brissonjo-sudo/action-first`, puis
`/plugin install action-first@action-first` (manifest `.claude-plugin/marketplace.json`).
La marketplace installe la version publiée (tag et commit épinglés), pas la branche `main`.
Le skill s'invoque alors avec `/action-first:action-first` ; copié dans
`~/.claude/skills/`, il s'invoque avec `/action-first`.

Sa description limite la sélection aux demandes explicites d'Action First ou de ce format.
Claude Code propose le champ de frontmatter `disable-model-invocation: true`, qui réserve
le skill à la commande `/` ; il n'est pas activé ici, car il empêcherait aussi l'activation
par une demande en langage naturel (« Utilise Action First »). Codex ignore ce champ.

## Désactivation

Dire « stop action first » ou « mode normal ». Pour un retrait permanent, supprimer le
skill ou le plugin avec la commande documentée par l'agent utilisé.
