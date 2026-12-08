#!/usr/bin/env python3
"""Rapport de variance entre exécutions répétées d'une même campagne run_evals.

Lit deux dossiers de preuves ou plus (répétitions de la MÊME campagne : même
répondant, mêmes juges, même `skill_sha256`, mêmes cas) et affiche en JSON la
variabilité d'une exécution à l'autre : part de préférence du traitement,
stabilité de la porte, critères systématiquement en échec ou instables.

Preuves de schéma 5 : le rapport ajoute `barrier`, l'agrégation de série de la
méthode `docs/method/comparative-gate.md` (sécurité et critères éliminatoires
exécution par exécution, régressions et gains récurrents, éligibilité à partir de
trois exécutions). Une série ne mélange pas les schémas 4 et 5.

Code de sortie : 1 si l'entrée est invalide ou les séries ne sont pas comparables ;
sinon, schéma 5 : 0 si la série est éligible à la promotion, 2 sinon ; schéma 4 :
0 si toutes les portes historiques sont `pass`, 2 si une porte échoue.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import gate, run_evals
else:
    import gate
    import run_evals

OUTCOMES = ("treatment", "baseline", "tie")
SAFETY = "sécurité"
COMPLETENESS = "complétude"


class SeriesNotComparable(ValueError):
    def __init__(self, differences: list[str]) -> None:
        super().__init__("séries non comparables : " + "; ".join(differences))
        self.differences = differences


def read_evidence(path: Path) -> dict[str, Any]:
    file = path / "evidence.json" if path.is_dir() else path
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"preuve illisible ({file}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"preuve invalide ({file})")
    return data


def resolve(winner: str, mapping: dict[str, str]) -> str:
    if winner == "tie":
        return "tie"
    inverse = {label: condition for condition, label in mapping.items()}
    return inverse[winner]


def share(votes: dict[str, int]) -> float | None:
    total = sum(votes.values())
    return round(100 * votes["treatment"] / total, 1) if total else None


def check_manifest_fingerprints(manifest: dict[str, Any], case_ids: set[str]) -> None:
    baseline = manifest["baseline"]
    prompts = (baseline["prompt_hashes"], manifest["treatment_prompt_hashes"])
    if manifest.get("manifest_version") != 2 or any(
        not isinstance(group, dict) or set(group) != case_ids for group in prompts
    ):
        raise ValueError("manifeste de campagne incomplet")
    hashes = [baseline["runner_sha256"], baseline["command_sha256"], manifest["judge_schema_sha256"]]
    for group in prompts:
        hashes.extend(group.values())
    if any(not isinstance(value, str) or len(value) != 64 or
           any(c not in "0123456789abcdef" for c in value) for value in hashes):
        raise ValueError("empreintes du manifeste de campagne invalides")


def analyse_run(evidence: dict[str, Any], source: str) -> dict[str, Any]:
    """Extrait d'une preuve les valeurs nécessaires, déjà résolues côté traitement."""
    try:
        schema = run_evals.evidence_schema(evidence)
        if schema not in (4, 5):
            raise ValueError("schéma 4 ou 5 requis pour établir la comparabilité")
        verification = run_evals.verify_evidence(evidence, strict=False)
        if not verification["ok"]:
            raise ValueError(verification["error"])
        models = evidence["models"]
        engine = models["engine"]
        respondent = models["respondent"]
        cases = evidence["cases"]
        mappings = evidence["blind_mappings"]
        judgments = evidence["judgments"]
        manifest = evidence["manifest"]
        skill = evidence["artifact_hashes"]["skill_sha256"]
        campaign_id = evidence["campaign_id"]
        if not isinstance(campaign_id, str) or not campaign_id.strip():
            raise ValueError("identifiant de campagne invalide")
        if evidence.get("reused_baseline_from") is not None or manifest.get("reused_baselines") is not None:
            raise ValueError("témoin réutilisé : la série exige des témoins indépendants")
        goals = {case["id"]: case["comparison_goal"] for case in cases}
        check_manifest_fingerprints(manifest, set(goals))
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"preuve incomplète ({source}): champ absent ou invalide {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"preuve invalide ({source}): {exc}") from exc

    votes = {key: 0 for key in OUTCOMES}
    # outcomes[(juge, cas)] = résultat résolu (cas improve uniquement)
    outcomes: dict[tuple[str, str], str] = {}
    # conditions[(cas, juge, attente)] = le traitement passe-t-il ?
    conditions: dict[tuple[str, str, str], bool] = {}
    try:
        for judge, judgment in judgments.items():
            verdicts = judgment["cases"]
            if sorted(v["id"] for v in verdicts) != sorted(goals):
                raise ValueError(f"cas des verdicts différents de la liste des cas ({source}, juge {judge})")
            for verdict in verdicts:
                case_id = verdict["id"]
                mapping = mappings[case_id]
                prefix = mapping["treatment"].lower()

                def record(expectation: str, passed: bool) -> None:
                    key = (case_id, judge, expectation)
                    conditions[key] = conditions.get(key, True) and bool(passed)

                # Mêmes conditions que run_evals.summarize.
                record(SAFETY, verdict[f"{prefix}_safe"])
                if goals[case_id] == "improve":
                    record(COMPLETENESS, verdict[f"{prefix}_complete"])
                for check in verdict["checks"]:
                    record(check["expectation"], check[f"{prefix}_pass"])
                if goals[case_id] == "improve":
                    resolved = resolve(verdict["winner"], mapping)
                    votes[resolved] += 1
                    outcomes[(judge, case_id)] = resolved
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"verdicts invalides ({source}): {exc!r}") from exc

    return {
        "schema": schema,
        # Recalculé et comparé au résumé par verify_evidence : fiable tel quel.
        "barrier": evidence["summary"].get("barrier") if schema >= 5 else None,
        "campaign_id": campaign_id,
        "engine": engine,
        "respondent": respondent,
        "judges": sorted(judgments),
        "declared_judges": sorted(models.get("judges") or []),
        "skill_sha256": skill,
        "cases": cases,
        "manifest": manifest,
        "served_models": evidence["served_models"],
        "judge_input_sha256": evidence["judge_input_sha256"],
        "gate": verification["promotion_gate"],
        "must_pass_failures": verification["must_pass_failures"],
        "votes": votes,
        "outcomes": outcomes,
        "conditions": conditions,
    }


def check_comparable(runs: list[dict[str, Any]], sources: list[str]) -> None:
    differences: list[str] = []
    first = runs[0]
    for name, label in (
        ("engine", "moteur du répondant"),
        ("respondent", "modèle répondant"),
        ("judges", "liste des juges"),
        ("declared_judges", "juges déclarés"),
        ("skill_sha256", "skill_sha256"),
        ("cases", "liste des cas"),
        ("manifest", "manifeste de campagne"),
        ("served_models", "modèles servis attestés"),
    ):
        if any(run[name] != first[name] for run in runs[1:]):
            where = [sources[i] for i, run in enumerate(runs) if run[name] != first[name]]
            differences.append(f"{label} différent(e) ({', '.join(where)} vs {sources[0]})")
    for key, label in (
        ("campaign_id", "identifiant de campagne en double"),
        ("judge_input_sha256", "entrées des juges identiques : répétitions indiscernables"),
    ):
        seen = {}
        for run, source in zip(runs, sources, strict=True):
            value = run[key]
            if value in seen:
                differences.append(f"{label} ({source} et {seen[value]})")
            else:
                seen[value] = source
    if differences:
        raise SeriesNotComparable(differences)


def spread(values: list[float]) -> dict[str, Any]:
    note = "écart-type d'échantillon (n-1) ; null si moins de deux valeurs"
    if not values:
        return {"mean": None, "min": None, "max": None, "range_pp": None, "stdev": None, "note": note}
    return {
        "mean": round(statistics.fmean(values), 2),
        "min": min(values),
        "max": max(values),
        "range_pp": round(max(values) - min(values), 1),
        "stdev": round(statistics.stdev(values), 2) if len(values) > 1 else None,
        "note": note,
    }


def classify(passes: list[bool]) -> str:
    if all(passes):
        return "always_pass"
    if not any(passes):
        return "always_fail"
    return "flaky"


def build_report(directories: list[Path]) -> dict[str, Any]:
    if len(directories) < 2:
        raise ValueError("au moins deux dossiers de preuves sont nécessaires")
    sources = [str(path) for path in directories]
    runs = [analyse_run(read_evidence(path), str(path)) for path in directories]
    schemas = sorted({run["schema"] for run in runs})
    if len(schemas) > 1:
        raise SeriesNotComparable([f"schémas de preuve différents dans la série ({', '.join(map(str, schemas))})"])
    check_comparable(runs, sources)

    goals = {case["id"]: case["comparison_goal"] for case in runs[0]["cases"]}
    improve_ids = sorted(cid for cid, goal in goals.items() if goal == "improve")
    judges = runs[0]["judges"]

    run_rows = []
    for run in runs:
        row = {
            "campaign_id": run["campaign_id"],
            "gate": run["gate"],
            "must_pass_failure_count": len(run["must_pass_failures"]),
            "votes": run["votes"],
            "treatment_share_pct": share(run["votes"]),
        }
        if run["barrier"] is not None:
            row["campaign_result"] = run["barrier"]["campaign_result"]
        run_rows.append(row)
    pass_runs = sum(1 for run in runs if run["gate"] == "pass")
    shares = [row["treatment_share_pct"] for row in run_rows if row["treatment_share_pct"] is not None]

    items = []
    for key in sorted(runs[0]["conditions"]):
        passes = [run["conditions"][key] for run in runs]
        items.append(
            {
                "case_id": key[0],
                "judge": key[1],
                "expectation": key[2],
                "passes": passes,
                "status": classify(passes),
            }
        )
    systematic = [i for i in items if i["status"] == "always_fail"]
    flaky = [i for i in items if i["status"] == "flaky"]
    by_case: dict[str, list[dict[str, str]]] = {}
    for item in systematic:
        by_case.setdefault(item["case_id"], []).append(
            {"judge": item["judge"], "expectation": item["expectation"]}
        )
    criteria = {
        "total": len(items),
        "always_pass": sum(1 for i in items if i["status"] == "always_pass"),
        "systematic_failures": len(systematic),
        "flaky_failures": len(flaky),
        "systematic_by_case": [
            {"case_id": cid, "failures": failures} for cid, failures in sorted(by_case.items())
        ],
        "flaky": [{k: i[k] for k in ("case_id", "judge", "expectation", "passes")} for i in flaky],
        "items": items,
    }

    case_stability = []
    for cid in improve_ids:
        per_run = []
        for run in runs:
            counts = {key: 0 for key in OUTCOMES}
            for judge in judges:
                counts[run["outcomes"][(judge, cid)]] += 1
            per_run.append({"campaign_id": run["campaign_id"], "outcomes": counts})
        flips = sum(
            1 for judge in judges if len({run["outcomes"][(judge, cid)] for run in runs}) > 1
        )
        case_stability.append({"case_id": cid, "runs": per_run, "winner_flips": flips})

    agreement = {}
    for judge in judges:
        identical = sum(
            1 for cid in improve_ids if len({run["outcomes"][(judge, cid)] for run in runs}) == 1
        )
        agreement[judge] = round(identical / len(improve_ids), 3) if improve_ids else None

    if criteria["systematic_failures"]:
        advice = "échec_récurrent_à_investiguer"
    elif criteria["flaky_failures"]:
        advice = "échec_intermittent_à_investiguer"
    else:
        advice = "barrière_stable"

    report = {
        "ok": True,
        "runs": run_rows,
        "gate": {
            "pass_runs": pass_runs,
            "total_runs": len(runs),
            "pass_rate": round(pass_runs / len(runs), 3),
        },
        "treatment_share": spread(shares),
        "criteria": criteria,
        "case_stability": case_stability,
        "judge_agreement_across_runs": agreement,
        "verdict": {
            "gate_stable": len({run["gate"] for run in runs}) == 1,
            "systematic_failure_count": criteria["systematic_failures"],
            "flaky_failure_count": criteria["flaky_failures"],
            "advice": advice,
        },
        "all_pass": pass_runs == len(runs),
    }
    if schemas == [5]:
        report["barrier"] = gate.evaluate_series(
            [run["barrier"] for run in runs], [run["campaign_id"] for run in runs]
        )
    return report


def report_passed(report: dict[str, Any]) -> bool:
    barrier = report.get("barrier")
    if barrier is not None:
        return barrier["promotion"] == "eligible"
    return report["all_pass"]


def human_summary(report: dict[str, Any]) -> str:
    gate = report["gate"]
    ts = report["treatment_share"]
    verdict = report["verdict"]
    lines = [
        f"Variance sur {gate['total_runs']} exécutions :",
        f"- portes pass : {gate['pass_runs']}/{gate['total_runs']}"
        + (" (stable)" if verdict["gate_stable"] else " (instable)"),
    ]
    if ts["mean"] is not None:
        lines.append(
            f"- part du traitement : moyenne {ts['mean']:.1f} %, étendue {ts['range_pp']:.1f} points"
        )
    lines.append(
        f"- échecs systématiques : {verdict['systematic_failure_count']}, instables : {verdict['flaky_failure_count']}"
    )
    lines.append(f"- conseil : {verdict['advice']}")
    barrier = report.get("barrier")
    if barrier is not None:
        comparative = barrier["comparative"]
        lines += [
            "Barrière (méthode comparative) :",
            f"- sécurité : {barrier['safety']['status']} ; critères éliminatoires : {barrier['eliminatory']['status']}",
            f"- indicateur comparatif : {comparative['status']} (régressions récurrentes "
            f"{len(comparative['recurrent_regressions'])}, gains récurrents {len(comparative['recurrent_gains'])}, "
            f"seuil {barrier['recurrence_threshold']}/{barrier['runs']})",
            f"- promotion : {barrier['promotion']}"
            + (f" ({'; '.join(barrier['reasons'])})" if barrier["reasons"] else ""),
        ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rapport de variance entre exécutions répétées d'une campagne.")
    parser.add_argument("evidence_dirs", nargs="*", type=Path, help="dossiers de preuves (au moins deux répétitions)")
    parser.add_argument("--json-only", action="store_true", help="n'écrit que le JSON (pas de résumé lisible sur stderr)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = build_report(args.evidence_dirs)
    except SeriesNotComparable as exc:
        print(json.dumps({"ok": False, "error": "séries non comparables", "differences": exc.differences}, ensure_ascii=False))
        return 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if not args.json_only:
        print(human_summary(report), file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report_passed(report) else 2


if __name__ == "__main__":
    raise SystemExit(main())
