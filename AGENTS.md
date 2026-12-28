# Contribution

`skills/action-first/SKILL.md` est la source canonique. Toute modification de comportement
doit mettre à jour la banque de cas et être évaluée avec/sans skill en contextes isolés.
Les validations statiques ne constituent pas une preuve comportementale.

## Publication du plugin

`.claude-plugin/marketplace.json` épingle la dernière release (`ref`, `sha`, `version`).
Après la publication d'une release, mettre à jour ces trois champs dans une PR séparée.
