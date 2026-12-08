#!/usr/bin/env python3
"""Rapport croisé multi-fournisseurs à partir de dossiers de preuves run_evals.

Lit deux dossiers de preuves ou plus (un par répondant) et affiche en JSON la
matrice répondant x juge, afin de détecter un biais d'auto-préférence.

Code de sortie : 0 si toutes les portes sont `pass`, 2 si une porte échoue,
1 si l'entrée est invalide.

Preuves de schéma 5 : chaque preuve est vérifiée (`run_evals.verify_evidence`,
cohérence interne comme avec `--allow-stale`) et la porte d'une campagne est le
`campaign_result` de la barrière recalculée (méthode
`docs/method/comparative-gate.md`) ; `gate` reste la barrière historique, à titre
d'information. Un rapport refuse de mêler les schémas, des listes éliminatoires
différentes ou des implémentations de barrière différentes. Les preuves
antérieures sont lues comme avant, sans vérification.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import run_evals
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_evals

VENDORS = {"claude": "Anthropic", "codex": "OpenAI"}
OUTCOMES = ("treatment", "baseline", "tie")


def vendor_of(engine: str) -> str:
    return VENDORS.get(engine, engine)


def read_evidence(path: Path) -> dict[str, Any]:
    file = path / "evidence.json" if path.is_dir() else path
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"preuve illisible ({file}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"preuve invalide ({file})")
    return data


def split_judge(key: str, default_engine: str) -> tuple[str, str]:
    """Retourne (moteur, modèle) : spec canonique `moteur:modèle` ou nom nu."""
    if ":" in key:
        engine, model = key.split(":", 1)
        return engine, model
    return default_engine, key


def resolve(winner: str, mapping: dict[str, str]) -> str:
    if winner == "tie":
        return "tie"
    inverse = {label: condition for condition, label in mapping.items()}
    return inverse[winner]


def share(votes: dict[str, int]) -> float | None:
    total = sum(votes.values())
    return round(100 * votes["treatment"] / total, 1) if total else None


def add_votes(into: dict[str, int], votes: dict[str, int]) -> None:
    for key in OUTCOMES:
        into[key] += votes[key]


def analyse_campaign(evidence: dict[str, Any], source: str) -> dict[str, Any]:
    try:
        models = evidence["models"]
        engine = models["engine"]
        respondent = models["respondent"]
        cases = evidence["cases"]
        mappings = evidence["blind_mappings"]
        judgments = evidence["judgments"]
        summary = evidence["summary"]
        skill = evidence["artifact_hashes"]["skill_sha256"]
        goals = {case["id"]: case["comparison_goal"] for case in cases}
    except (KeyError, TypeError) as exc:
        raise ValueError(f"preuve incomplète ({source}): champ absent {exc}") from exc
    if not judgments:
        raise ValueError(f"aucun verdict de juge ({source})")
    barrier = checked_barrier(evidence, summary, source)
    respondent_model = respondent.split(":", 1)[1] if respondent.startswith(f"{engine}:") else respondent
    respondent_vendor = vendor_of(engine)
    campaign_id = evidence.get("campaign_id") or Path(source).name

    judges: list[dict[str, Any]] = []
    # outcomes[case_id][judge_spec] = résultat résolu, pour les cas improve
    outcomes: dict[str, dict[str, str]] = {}
    neutral_pass: dict[str, bool] = {case_id: True for case_id, goal in goals.items() if goal == "neutral"}
    judge_vendor_by_spec: dict[str, str] = {}
    for key, judgment in judgments.items():
        judge_engine, judge_model = split_judge(key, engine)
        spec = f"{judge_engine}:{judge_model}"
        judge_vendor = vendor_of(judge_engine)
        judge_vendor_by_spec[spec] = judge_vendor
        votes = {"treatment": 0, "baseline": 0, "tie": 0}
        try:
            for verdict in judgment["cases"]:
                case_id = verdict["id"]
                mapping = mappings[case_id]
                if goals[case_id] == "improve":
                    resolved = resolve(verdict["winner"], mapping)
                    votes[resolved] += 1
                    outcomes.setdefault(case_id, {})[spec] = resolved
                else:
                    prefix = mapping["treatment"].lower()
                    if not all(check[f"{prefix}_pass"] for check in verdict["checks"]):
                        neutral_pass[case_id] = False
        except (KeyError, TypeError) as exc:
            raise ValueError(f"verdicts invalides ({source}, juge {key}): {exc}") from exc
        judges.append(
            {
                "judge": spec,
                "judge_vendor": judge_vendor,
                "votes": votes,
                "own_vendor": judge_vendor == respondent_vendor,
            }
        )

    same = {"treatment": 0, "baseline": 0, "tie": 0}
    other = {"treatment": 0, "baseline": 0, "tie": 0}
    for judge in judges:
        add_votes(same if judge["own_vendor"] else other, judge["votes"])
    same_share, other_share = share(same), share(other)

    disagreements = []
    for case_id in sorted(outcomes):
        per_judge = outcomes[case_id]
        divergent = any(
            per_judge[a] != per_judge[b] and judge_vendor_by_spec[a] != judge_vendor_by_spec[b]
            for a in per_judge
            for b in per_judge
            if a < b
        )
        if divergent:
            disagreements.append(
                {
                    "campaign_id": campaign_id,
                    "respondent": f"{engine}:{respondent_model}",
                    "case_id": case_id,
                    "outcomes": dict(sorted(per_judge.items())),
                }
            )

    return {
        "campaign_id": campaign_id,
        "respondent": {"engine": engine, "model": respondent_model, "vendor": respondent_vendor},
        "skill_sha256": skill,
        "gate": summary.get("promotion_gate"),
        "must_pass_failures": summary.get("must_pass_failures", []),
        "_campaign_result": barrier["campaign_result"] if barrier else None,
        "_eliminatory": barrier["eliminatory"] if barrier else None,
        "_barrier_rule": barrier["rule"] if barrier else None,
        "cases": cases,
        "_judges": judges,
        "_same": same,
        "_other": other,
        "_self_preference": {
            "campaign_id": campaign_id,
            "respondent": {"engine": engine, "model": respondent_model, "vendor": respondent_vendor},
            "same_vendor": {"votes": same, "treatment_share_pct": same_share},
            "other_vendor": {"votes": other, "treatment_share_pct": other_share},
            "difference_pp": (
                round(same_share - other_share, 1)
                if same_share is not None and other_share is not None
                else None
            ),
        },
        "_disagreements": disagreements,
        "_neutral": neutral_pass,
    }


def checked_barrier(evidence: dict[str, Any], summary: dict[str, Any], source: str) -> dict[str, Any] | None:
    """Schéma 5 : barrière recalculée par verify ; avant : None (lecture historique)."""
    if evidence.get("schema_version") != 5:
        if "barrier" in summary or "eliminatory" in evidence:
            raise ValueError(f"barrière de schéma 5 dans une preuve d'un autre schéma ({source})")
        return None
    try:
        verification = run_evals.verify_evidence(evidence, strict=False)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"preuve invalide ({source}): {exc}") from exc
    if not verification.get("ok"):
        raise ValueError(f"preuve invalide ({source}): {verification.get('error')}")
    return {
        "campaign_result": verification["barrier"]["campaign_result"],
        "eliminatory": evidence["artifact_hashes"]["eliminatory_json_sha256"],
        "rule": json.dumps(evidence["manifest"]["barrier"], sort_keys=True),
    }


def campaign_passed(analysis: dict[str, Any]) -> bool:
    """Schéma 5 : `campaign_result` ; avant : barrière historique."""
    if analysis["_campaign_result"] is not None:
        return analysis["_campaign_result"] == "pass"
    return analysis["gate"] == "pass"


def build_report(directories: list[Path]) -> dict[str, Any]:
    if not directories:
        raise ValueError("aucun dossier de preuve fourni")
    analyses = [analyse_campaign(read_evidence(path), str(path)) for path in directories]

    warnings: list[str] = []
    if len({a["skill_sha256"] for a in analyses}) > 1:
        warnings.append("skill_sha256 différents entre campagnes")
    if any(a["cases"] != analyses[0]["cases"] for a in analyses[1:]):
        warnings.append("listes de cas différentes entre campagnes")
    if len({a["_campaign_result"] is None for a in analyses}) > 1:
        warnings.append("barrière historique et barrière comparative (schéma 5) mêlées entre campagnes")
    if len({a["_eliminatory"] for a in analyses if a["_eliminatory"]}) > 1:
        warnings.append("listes éliminatoires différentes entre campagnes")
    if len({a["_barrier_rule"] for a in analyses if a["_barrier_rule"]}) > 1:
        warnings.append("règles ou implémentations de barrière différentes entre campagnes")
    if warnings:
        raise CampaignsNotComparable(warnings)

    matrix = []
    pairs: dict[tuple[str, str], dict[str, int]] = {}
    for a in analyses:
        for judge in a["_judges"]:
            matrix.append(
                {
                    "campaign_id": a["campaign_id"],
                    "respondent": a["respondent"],
                    **judge,
                }
            )
            key = (a["respondent"]["vendor"], judge["judge_vendor"])
            add_votes(pairs.setdefault(key, {"treatment": 0, "baseline": 0, "tie": 0}), judge["votes"])

    neutral_ids = sorted({cid for a in analyses for cid in a["_neutral"]})
    neutral_cases = [
        {
            "case_id": cid,
            "respondents": [
                {
                    "campaign_id": a["campaign_id"],
                    "respondent": a["respondent"],
                    "all_treatment_pass": a["_neutral"][cid],
                }
                for a in analyses
            ],
        }
        for cid in neutral_ids
    ]

    campaigns = []
    for a in analyses:
        campaign = {k: a[k] for k in ("campaign_id", "respondent", "skill_sha256", "gate", "must_pass_failures")}
        if a["_campaign_result"] is not None:
            campaign["campaign_result"] = a["_campaign_result"]
        campaigns.append(campaign)

    return {
        "ok": True,
        "campaigns": campaigns,
        "matrix": matrix,
        "by_vendor_pair": [
            {
                "respondent_vendor": rv,
                "judge_vendor": jv,
                "votes": votes,
                "treatment_share_pct": share(votes),
            }
            for (rv, jv), votes in sorted(pairs.items())
        ],
        "self_preference": [a["_self_preference"] for a in analyses],
        "vendor_disagreements": [d for a in analyses for d in a["_disagreements"]],
        "neutral_cases": neutral_cases,
        "consistent_skill": True,
        "unanimous_pass": all(campaign_passed(a) for a in analyses),
        "warnings": warnings,
    }


class CampaignsNotComparable(ValueError):
    def __init__(self, warnings: list[str]) -> None:
        super().__init__("campagnes non comparables")
        self.warnings = warnings


def human_summary(report: dict[str, Any]) -> str:
    lines = ["Rapport croisé :"]
    for c in report["campaigns"]:
        r = c["respondent"]
        result = f", barrière {c['campaign_result']}" if "campaign_result" in c else ""
        lines.append(f"- {c['campaign_id']} ({r['vendor']}/{r['model']}) : porte {c['gate']}{result}")
    for s in report["self_preference"]:
        diff = s["difference_pp"]
        lines.append(
            f"- auto-préférence {s['respondent']['model']} : "
            + ("indéterminée" if diff is None else f"{diff:+.1f} points")
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rapport croisé multi-fournisseurs des preuves d'évaluation.")
    parser.add_argument("evidence_dirs", nargs="+", type=Path, help="dossiers de preuves (un par répondant)")
    parser.add_argument("--json-only", action="store_true", help="n'écrit que le JSON (pas de résumé lisible sur stderr)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = build_report(args.evidence_dirs)
    except CampaignsNotComparable as exc:
        print(json.dumps({"ok": False, "error": str(exc), "warnings": exc.warnings}, ensure_ascii=False))
        return 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if not args.json_only:
        print(human_summary(report), file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["unanimous_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
