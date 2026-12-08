#!/usr/bin/env python3
"""Lance plusieurs exécutions identiques d'une campagne pour mesurer la variance.

Chaque exécution appelle `run_evals.py run` avec l'identifiant `<base>-rep<k>` ; les
arguments après `--` sont transmis tels quels. Le rapport agrégé se calcule ensuite avec
`variance_report.py`. Les exécutions d'une série sont lancées l'une après l'autre.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_EVALS = ROOT / "scripts" / "run_evals.py"


def series_ids(base: str, start: int, count: int) -> list[str]:
    if not base or not base.replace("-", "").replace("_", "").replace(".", "").isalnum():
        raise ValueError("identifiant de base invalide (lettres, chiffres, - _ . uniquement)")
    if start < 1 or count < 1:
        raise ValueError("--start et --count doivent être >= 1")
    return [f"{base}-rep{index}" for index in range(start, start + count)]


def campaign_result(report: dict) -> str | None:
    """Résultat qui fixe le code de sortie de `run` : `barrier` (schéma 5), sinon la barrière historique."""
    barrier = report.get("barrier")
    if isinstance(barrier, dict):
        return barrier.get("campaign_result")
    return report.get("promotion_gate")


def run_series(base: str, start: int, count: int, passthrough: list[str]) -> list[dict]:
    # Bloque également les formes --option=valeur et les abréviations d'argparse.
    for token in passthrough:
        option = token.split("=", 1)[0]
        if option.startswith("--") and len(option) > 2:
            if "--campaign-id".startswith(option):
                raise ValueError("--campaign-id est dérivé de <base>")
            if "--reuse-baseline-from".startswith(option):
                raise ValueError("une série doit régénérer ses témoins à chaque répétition")
    reports = []
    for campaign_id in series_ids(base, start, count):
        command = [sys.executable, str(RUN_EVALS), "run", "--campaign-id", campaign_id, *passthrough]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        try:
            report = json.loads(completed.stdout)
            if not isinstance(report, dict):
                raise ValueError("sortie illisible")
        except ValueError:
            report = {"ok": False, "error": completed.stderr.strip()[-400:] or "sortie illisible"}
        # Le runner renvoie 2 pour une preuve valide dont la barrière échoue.
        if report.get("ok") is True and (completed.returncode, campaign_result(report)) not in (
            (0, "pass"), (2, "fail")
        ):
            report = {"ok": False, "error": f"code de sortie ou barrière incohérents ({completed.returncode})"}
        report["campaign_id"] = campaign_id
        reports.append(report)
        if not report.get("ok"):
            break
    return reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Arguments de run_evals.py run après --.",
        allow_abbrev=False,
    )
    parser.add_argument("base", help="préfixe des identifiants (ex. 2026-12-var-claude)")
    parser.add_argument("--count", type=int, default=3, help="nombre d'exécutions (défaut 3)")
    parser.add_argument("--start", type=int, default=1, help="numéro de la première exécution")
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    passthrough = argv[split + 1:]
    try:
        reports = run_series(args.base, args.start, args.count, passthrough)
    except ValueError as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1
    summary = {
        "ok": all(report.get("ok") for report in reports) and len(reports) == args.count,
        "runs": [
            {"campaign_id": r["campaign_id"], "ok": r.get("ok"), "promotion_gate": r.get("promotion_gate"),
             "campaign_result": (r.get("barrier") or {}).get("campaign_result"),
             "votes": r.get("preference_votes_on_improvement_cases"), "error": r.get("error")}
            for r in reports
        ],
        "next": "python scripts/variance_report.py "
                + " ".join(f"eval/evidence/{r['campaign_id']}" for r in reports if r.get("ok")),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
