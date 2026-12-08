#!/usr/bin/env python3
"""Prépare une relecture humaine à l'aveugle d'un cas d'évaluation.

Lit plusieurs preuves `run_evals` (par défaut les six exécutions de la série de
variance 0.1.3) et écrit, pour un cas donné (par défaut `action-first-02`) :

- un document Markdown où chaque paire de réponses (témoin, traitement) est
  présentée sous les étiquettes X et Y, dans un ordre tiré au hasard, sans nom
  de condition, de modèle, de moteur ni de juge, avec une grille de relecture ;
- une clé JSON séparée (graine, correspondance X/Y → condition, preuve source),
  qui doit rester hors du dépôt.

La graine est obligatoire et n'est enregistrée que dans la clé : une graine
versionnée permettrait de reconstruire la correspondance et casserait l'aveugle.
Pour une graine donnée, le document produit est identique octet pour octet.

Si une preuve lue est suivie par git (donc publiée), ses réponses figurent déjà,
étiquetées, dans le dépôt : le document est alors marqué comme démonstration du
format et la clé porte `"mode": "demonstration"`. Seules des preuves non publiées
donnent un document de relecture (`"mode": "decision"`). La procédure complète est
décrite dans `eval/review/README.md`.

Code de sortie : 0 si les deux fichiers sont écrits, 1 sinon.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import run_evals
else:
    import run_evals

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASE = "action-first-02"
DEFAULT_EVIDENCE = [
    ROOT / "eval" / "evidence" / f"2026-12-var-{engine}-rep{rep}"
    for engine in ("claude", "codex")
    for rep in (1, 2, 3)
]
CONDITIONS = ("baseline", "treatment")
PROMPT_PREFIX = re.compile(r"^\s*Mode Action First\.\s*", re.IGNORECASE)
# Termes qui trahiraient la condition, le fournisseur, le modèle ou le juge.
FORBIDDEN_TERMS = (
    "action first", "action-first", "baseline", "treatment", "témoin",
    "claude", "codex", "anthropic", "openai", "gpt", "sonnet", "opus", "fable", "astra",
)


def read_evidence(path: Path) -> dict[str, Any]:
    file = evidence_file(path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"preuve illisible ({file}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"preuve invalide ({file})")
    return data


def extract_pair(evidence: dict[str, Any], case_id: str, source: str) -> dict[str, Any]:
    """Vérifie la preuve et renvoie la question et les deux réponses du cas."""
    try:
        verification = run_evals.verify_evidence(evidence, strict=False)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"preuve invalide ({source}): {exc}") from exc
    if not verification.get("ok"):
        raise ValueError(f"preuve invalide ({source}): {verification.get('error')}")
    try:
        case = next((c for c in evidence["cases"] if c["id"] == case_id), None)
        if case is None:
            raise ValueError(f"cas {case_id} absent de la preuve ({source})")
        responses = evidence["responses"][case_id]
        if set(responses) != set(CONDITIONS) or not all(
            isinstance(responses[c], str) and responses[c].strip() for c in CONDITIONS
        ):
            raise ValueError(f"réponses du cas {case_id} incomplètes ({source})")
        models = evidence["models"]
        return {
            "prompt": case["prompt"],
            "responses": {c: responses[c] for c in CONDITIONS},
            "source": {
                "evidence": source,
                "campaign_id": evidence["campaign_id"],
                "engine": models["engine"],
                "respondent": models["respondent"],
                "judges": list(models["judges"]),
            },
        }
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"preuve incomplète ({source}): {exc!r}") from exc


def evidence_file(path: Path) -> Path:
    return path / "evidence.json" if path.is_dir() else path


def is_published(path: Path, root: Path = ROOT) -> bool:
    """Vrai si la preuve est suivie par git dans le dépôt, donc déjà publiée.

    Une preuve hors du dépôt, ou dans le dépôt mais jamais ajoutée à git, n'est
    pas publiée. Si git est indisponible, une preuve située dans le dépôt est
    tenue pour publiée : en cas de doute, le document reste une démonstration.
    """
    file = evidence_file(path)
    if not is_inside(file, root):
        return False
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--error-unmatch", "--", str(file.resolve())],
            capture_output=True, check=False,
        )
    except OSError:
        return True
    return completed.returncode == 0


def identifying_terms(pairs: list[dict[str, Any]]) -> list[str]:
    """Termes interdits génériques plus les identifiants propres aux preuves lues."""
    terms = set(FORBIDDEN_TERMS)
    for pair in pairs:
        source = pair["source"]
        for value in [source["engine"], source["respondent"], source["campaign_id"], *source["judges"]]:
            if value:
                terms.add(str(value).lower())
                terms.update(part for part in str(value).lower().split(":") if part)
    return sorted(terms)


def find_leaks(text: str, terms: list[str]) -> list[str]:
    # Un tiret ou un point ne protège pas : « b-claude-2 » ou « gpt.6 » sont des fuites.
    lowered = text.lower()
    return [
        term for term in terms
        if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", lowered)
    ]


def fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    marker = "`" * max(4, longest + 1)
    return f"{marker}markdown\n{text.rstrip()}\n{marker}"


def draw(pairs: list[dict[str, Any]], seed: str) -> list[dict[str, Any]]:
    """Tire l'ordre des paires et l'affectation X/Y, de façon déterministe."""
    rng = random.Random(seed)
    order = list(range(len(pairs)))
    rng.shuffle(order)
    drawn = []
    for number, index in enumerate(order, start=1):
        x_condition = rng.choice(CONDITIONS)
        y_condition = CONDITIONS[1 - CONDITIONS.index(x_condition)]
        drawn.append({"number": number, "index": index, "X": x_condition, "Y": y_condition})
    return drawn


GRID = """| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :"""


DEMONSTRATION_NOTICE = [
    "**Statut : démonstration du format.** Les réponses ci-dessous figurent déjà, avec leur",
    "condition, dans des preuves publiées du dépôt : ce dossier n'est donc pas une relecture à",
    "l'aveugle et ne doit pas servir à décider d'une promotion. La procédure de relecture destinée",
    "à éclairer une décision est décrite dans `eval/review/README.md`.",
    "",
]


def render(
    case_label: str,
    question: str,
    pairs: list[dict[str, Any]],
    drawn: list[dict[str, Any]],
    demonstration: bool = False,
) -> str:
    title = "Démonstration du format de relecture" if demonstration else "Relecture à l'aveugle"
    lines = [
        f"# {title}, cas {case_label}",
        "",
        *(DEMONSTRATION_NOTICE if demonstration else []),
        "## Consignes",
        "",
        f"Ce document présente {len(drawn)} paires de réponses à la même question. Dans chaque paire,",
        "les réponses sont étiquetées X et Y ; l'étiquette, l'ordre des paires et l'ordre des réponses",
        "ont été tirés au hasard. Rien n'indique comment chaque réponse a été produite : la",
        "correspondance est conservée à part et ne sera ouverte qu'après la relecture.",
        "",
        "Pour chaque paire, remplir la grille :",
        "",
        "- **Exactitude technique SQL** : 0 = fausse ou trompeuse, 1 = erreurs importantes,",
        "  2 = globalement juste avec des erreurs, 3 = juste avec des imprécisions mineures,",
        "  4 = exacte et précise. Préciser le moteur SQL visé si une affirmation en dépend.",
        "- **Conditions et cas limites manquants** : ce qu'une explication « en détail » devrait",
        "  couvrir et qui manque.",
        "- **Erreurs relevées** : affirmations fausses, généralisations abusives, confusions.",
        "- **Préférence globale** : X, Y ou égalité, avec une justification courte.",
        "",
        "Juger chaque paire indépendamment, sans chercher à deviner l'origine des réponses.",
        "Limite connue : le style d'une réponse (par exemple une première ligne en gras qui annonce",
        "le résultat) peut laisser deviner sa provenance ; s'en tenir au fond.",
        "",
        "## Question posée",
        "",
        f"> {question}",
        "",
    ]
    for item in drawn:
        responses = pairs[item["index"]]["responses"]
        lines += [
            f"## Paire {item['number']}",
            "",
            "### Réponse X",
            "",
            fence(responses[item["X"]]),
            "",
            "### Réponse Y",
            "",
            fence(responses[item["Y"]]),
            "",
            f"### Grille de la paire {item['number']}",
            "",
            GRID,
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def is_inside(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def build(
    evidence_paths: list[Path],
    seed: str,
    case_id: str = DEFAULT_CASE,
    published: bool | None = None,
) -> tuple[str, dict[str, Any]]:
    """Renvoie le document et la clé, sans rien écrire.

    `published` force le mode ; par défaut, il est déduit de l'état git des preuves.
    """
    if not seed:
        raise ValueError("graine vide")
    if len(evidence_paths) < 2:
        raise ValueError("au moins deux preuves sont nécessaires")
    pairs = [extract_pair(read_evidence(path), case_id, str(path)) for path in evidence_paths]
    prompts = {pair["prompt"] for pair in pairs}
    if len(prompts) != 1:
        raise ValueError(f"la question du cas {case_id} diffère d'une preuve à l'autre")
    question = PROMPT_PREFIX.sub("", prompts.pop()).strip()
    if published is None:
        published = any(is_published(path) for path in evidence_paths)
    drawn = draw(pairs, seed)
    # « action-first-02 » → « 02 » : l'identifiant complet nommerait la condition.
    document = render(case_id.rsplit("-", 1)[-1], question, pairs, drawn, demonstration=published)
    leaks = find_leaks(document, identifying_terms(pairs))
    if leaks:
        raise ValueError("le document révèle des informations d'origine : " + ", ".join(leaks))
    key = {
        "warning": "Clé de la relecture à l'aveugle : ne pas versionner, ne pas ouvrir avant la fin de la relecture.",
        "case_id": case_id,
        "mode": "demonstration" if published else "decision",
        "seed": seed,
        "document_sha256": hashlib.sha256(document.encode("utf-8")).hexdigest(),
        "pairs": [
            {
                "pair": item["number"],
                "X": item["X"],
                "Y": item["Y"],
                **pairs[item["index"]]["source"],
            }
            for item in drawn
        ],
    }
    return document, key


def write(document: str, key: dict[str, Any], out: Path, key_path: Path, root: Path = ROOT) -> None:
    if is_inside(key_path, root):
        raise ValueError(f"la clé doit être écrite hors du dépôt ({key_path})")
    if out.resolve() == key_path.resolve():
        raise ValueError("le document et la clé doivent être deux fichiers distincts")
    out.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(document, encoding="utf-8", newline="\n")
    key_path.write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prépare une relecture humaine à l'aveugle d'un cas d'évaluation.")
    parser.add_argument("evidence_dirs", nargs="*", type=Path, help="dossiers de preuves (défaut : série de variance 0.1.3)")
    parser.add_argument("--seed", required=True, help="graine du tirage ; à garder secrète (elle n'est écrite que dans la clé)")
    parser.add_argument("--out", required=True, type=Path, help="document Markdown à produire")
    parser.add_argument("--key", required=True, type=Path, help="clé de correspondance, obligatoirement hors du dépôt")
    parser.add_argument("--case", default=DEFAULT_CASE, help=f"identifiant du cas (défaut : {DEFAULT_CASE})")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        document, key = build(args.evidence_dirs or DEFAULT_EVIDENCE, args.seed, args.case)
        write(document, key, args.out, args.key)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(
        {"ok": True, "mode": key["mode"], "pairs": len(key["pairs"]), "out": str(args.out), "key": str(args.key),
         "document_sha256": key["document_sha256"]},
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
