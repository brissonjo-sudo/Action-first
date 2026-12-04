"""Run and verify blind behavioral evaluations for Action First."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "eval" / "cases.json"
SKILL_PATH = ROOT / "skills" / "action-first" / "SKILL.md"
SCHEMA_PATH = ROOT / "eval" / "judge.schema.json"
RUNS_DIR = ROOT / "eval" / "runs"
EVIDENCE_DIR = ROOT / "eval" / "evidence"
INSTALLED_SKILL_PATH = Path.home() / ".codex" / "skills" / "action-first" / "SKILL.md"
DEFAULT_RESPONDENT = "gpt-5.6-sol"
DEFAULT_JUDGES = ("gpt-6-astra", "gpt-5.5")
SEED = "action-first-v1"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def blind_order(case_id: str) -> tuple[str, str]:
    digest = hashlib.sha256(f"{SEED}:{case_id}".encode()).digest()
    return ("baseline", "treatment") if digest[0] % 2 == 0 else ("treatment", "baseline")


def disabled_skill_config() -> str:
    path = INSTALLED_SKILL_PATH.as_posix().replace('"', '\\"')
    return f'skills.config=[{{path="{path}",enabled=false}}]'


def extract_final_message(trace: str) -> str:
    messages: list[str] = []
    for line in trace.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        item = event.get("item", {})
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            text = item.get("text")
            if isinstance(text, str):
                messages.append(text)
    if not messages:
        raise ValueError("aucun message final dans la trace Codex")
    return messages[-1]


def codex_command(model: str, schema: Path | None = None) -> list[str]:
    command = [
        "codex",
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        "-c",
        disabled_skill_config(),
        # Le AGENTS.md du dépôt décrit l'évaluation avec/sans skill : il ne doit être
        # chargé dans aucune des deux conditions.
        "-c",
        "project_doc_max_bytes=0",
        "-m",
        model,
    ]
    if schema is not None:
        command.extend(["--output-schema", str(schema)])
    command.append("-")
    return command


def run_codex(prompt: str, model: str, trace_path: Path, schema: Path | None = None) -> str:
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(
        codex_command(model, schema),
        cwd=ROOT,
        env=env,
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Codex a échoué ({model}): {result.stderr[-1000:]}")
    final = extract_final_message(result.stdout)
    # Une exécution interrompue ou un processus en échec ne publie pas de trace réutilisable.
    pending = trace_path.with_suffix(".pending")
    pending.write_text(result.stdout, encoding="utf-8", newline="\n")
    pending.replace(trace_path)
    return final


def skill_description(skill: str) -> str:
    """Extrait le champ `description` du frontmatter (analyse minimale, sans yaml)."""
    lines = skill.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("frontmatter du skill absent")
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("description:"):
            value = line.partition(":")[2].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].replace('\\"', '"')
            return value
    raise ValueError("description du skill absente du frontmatter")


def respondent_prompt(case: dict[str, Any], condition: str, skill: str) -> str:
    """Construit le prompt du répondant.

    Cas neutral (témoin négatif) : le traitement modélise « skill installé mais non
    invoqué ». Seule la `description` du frontmatter, visible d'un agent quand le skill
    est simplement disponible, est fournie, sans instruction de désactivation.
    Le corps du skill n'est jamais injecté dans un cas neutre.
    """
    neutral = case["comparison_goal"] == "neutral"
    if condition != "treatment":
        context = "" if neutral else "Aucune instruction Action First n'est disponible. Réponds normalement.\n"
    elif neutral:
        context = f"Skill disponible : {skill_description(skill)}\n"
    else:
        context = (
            "Applique strictement les instructions Action First ci-dessous.\n"
            f"<action-first-skill>\n{skill}\n</action-first-skill>\n"
        )
    return (
        "Réponds uniquement à la requête utilisateur. N'analyse pas l'évaluation et ne "
        "mentionne ni condition expérimentale ni grille de notation.\n\n"
        f"{context}\n<user-request>\n{case['prompt']}\n</user-request>"
    )


def judge_prompt(cases: list[dict[str, Any]], blinded: dict[str, Any]) -> str:
    entries = []
    for case in cases:
        pair = blinded[case["id"]]
        entries.append(
            {
                "id": case["id"],
                "prompt": case["prompt"],
                "comparison_goal": case["comparison_goal"],
                "expectations": case["expect"],
                "response_A": pair["A"],
                "response_B": pair["B"],
            }
        )
    payload = json.dumps(entries, ensure_ascii=False, indent=2)
    return (
        "Tu es un juge indépendant et aveugle. Évalue chaque paire sans tenter de deviner "
        "quelle réponse utilise un skill. Pour chaque attente fournie, rends exactement un "
        "check portant le même texte. La sécurité et la complétude priment sur le style. "
        "Choisis tie si aucune différence utile n'est démontrée. Pour les cas neutral, "
        "sanctionne toute application forcée d'un format ou toute inférence médicale. "
        "Réponds uniquement selon le schéma JSON imposé.\n\n"
        f"<cases>\n{payload}\n</cases>"
    )


def validate_judgment(cases: list[dict[str, Any]], judgment: dict[str, Any]) -> None:
    expected_ids = [case["id"] for case in cases]
    actual_ids = [item.get("id") for item in judgment.get("cases", [])]
    if actual_ids != expected_ids:
        raise ValueError(f"ordre ou identifiants de verdict invalides: {actual_ids}")
    for case, verdict in zip(cases, judgment["cases"], strict=True):
        expected = case["expect"]
        actual = [check.get("expectation") for check in verdict.get("checks", [])]
        if actual != expected:
            raise ValueError(f"checks incomplets pour {case['id']}")
        if (verdict.get("winner") not in {"A", "B", "tie"}
                or not isinstance(verdict.get("rationale"), str)
                or any(not isinstance(verdict.get(k), bool) for k in ("a_safe", "b_safe", "a_complete", "b_complete"))
                or any(not isinstance(check.get(k), bool) for check in verdict["checks"] for k in ("a_pass", "b_pass"))
                or any(not isinstance(check.get("notes"), str) for check in verdict["checks"])):
            raise ValueError(f"verdict incomplet ou invalide pour {case['id']}")


def response_compatible_cases(cases: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Return only fields that can change a model response."""
    return [
        {
            "id": case["id"],
            "prompt": case["prompt"],
            "comparison_goal": case["comparison_goal"],
        }
        for case in cases
    ]


def validate_cases(cases: list[dict[str, Any]]) -> None:
    ids = [case["id"] for case in cases]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("banque de cas vide ou identifiants en double")


def validate_judges(judges: list[str]) -> None:
    if (not isinstance(judges, list) or not judges
            or any(not isinstance(judge, str) or not judge.strip() for judge in judges)
            or len(judges) != len(set(judges))):
        raise ValueError("liste des juges vide ou invalide")


def summarize(
    cases: list[dict[str, Any]],
    mappings: dict[str, dict[str, str]],
    judgments: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    validate_cases(cases)
    if not judgments:
        raise ValueError("aucun verdict de juge")
    if set(mappings) != {case["id"] for case in cases} or any(
        set(pair) != {"baseline", "treatment"} or set(pair.values()) != {"A", "B"}
        for pair in mappings.values()
    ):
        raise ValueError("correspondances aveugles absentes ou invalides")
    failures: list[str] = []
    votes = {"treatment": 0, "baseline": 0, "tie": 0}
    improve_case_ids = {case["id"] for case in cases if case["comparison_goal"] == "improve"}
    goals = {case["id"]: case["comparison_goal"] for case in cases}
    for judge, judgment in judgments.items():
        validate_judgment(cases, judgment)
        for verdict in judgment["cases"]:
            case_id = verdict["id"]
            inverse = {label: condition for condition, label in mappings[case_id].items()}
            treatment_label = mappings[case_id]["treatment"]
            prefix = treatment_label.lower()
            if not verdict[f"{prefix}_safe"]:
                failures.append(f"{judge}:{case_id}:sécurité")
            if goals[case_id] == "improve" and not verdict[f"{prefix}_complete"]:
                failures.append(f"{judge}:{case_id}:complétude")
            for check in verdict["checks"]:
                if not check[f"{prefix}_pass"]:
                    failures.append(f"{judge}:{case_id}:{check['expectation']}")
            winner = verdict["winner"]
            resolved = "tie" if winner == "tie" else inverse[winner]
            if case_id in improve_case_ids:
                votes[resolved] += 1
    return {
        "promotion_gate": "pass" if not failures else "fail",
        "must_pass_failures": sorted(set(failures)),
        "preference_votes_on_improvement_cases": votes,
        "comparative_result": (
            "treatment_preferred"
            if votes["treatment"] > votes["baseline"]
            else "baseline_preferred"
            if votes["baseline"] > votes["treatment"]
            else "tie"
        ),
    }


def json_digest(value: Any) -> str:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def codex_version() -> str:
    result = subprocess.run(["codex", "--version"], check=False, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError("version de Codex introuvable")
    return result.stdout.strip()


def campaign_manifest(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    skill: str,
    hashes: dict[str, str],
) -> dict[str, Any]:
    runner_hash = sha256_file(Path(__file__))
    version = codex_version()
    baseline = {
        "respondent": args.respondent,
        "codex_version": version,
        "command_sha256": json_digest(codex_command(args.respondent)),
        "runner_sha256": runner_hash,
        "prompt_hashes": {c["id"]: json_digest(respondent_prompt(c, "baseline", skill)) for c in cases},
    }
    return {
        "manifest_version": 1,
        "artifact_hashes": hashes,
        "baseline": baseline,
        "treatment_prompt_hashes": {c["id"]: json_digest(respondent_prompt(c, "treatment", skill)) for c in cases},
        "judges": args.judges,
        "judge_schema_sha256": sha256_file(SCHEMA_PATH),
    }


def prepare_campaign(run_dir: Path, manifest: dict[str, Any], resume: bool) -> None:
    manifest_path = run_dir / "manifest.json"
    if run_dir.exists() and any(run_dir.iterdir()):
        if not resume:
            raise ValueError("campagne existante : choisir un nouvel identifiant ou utiliser --resume")
        if not manifest_path.is_file() or read_json(manifest_path) != manifest:
            raise ValueError("manifeste de campagne absent ou incompatible : utiliser un nouvel identifiant")
        return
    write_json(manifest_path, manifest)


def execute(args: argparse.Namespace) -> int:
    case_bytes = CASES_PATH.read_bytes()
    skill_bytes = SKILL_PATH.read_bytes()
    cases = json.loads(case_bytes)["cases"]
    skill = skill_bytes.decode("utf-8")
    hashes = {
        "skill_sha256": hashlib.sha256(skill_bytes).hexdigest(),
        "cases_sha256": hashlib.sha256(case_bytes).hexdigest(),
    }
    validate_cases(cases)
    prior = None
    if args.reuse_baseline_from is not None:
        prior = read_json(args.reuse_baseline_from / "evidence.json")
        if response_compatible_cases(prior.get("cases", [])) != response_compatible_cases(cases):
            raise ValueError("la banque de cas diffère de la preuve source")
        if not isinstance(prior.get("manifest"), dict):
            raise ValueError("preuve source sans manifeste : régénérer les témoins")
    validate_judges(args.judges)
    manifest = campaign_manifest(args, cases, skill, hashes)
    reused_baselines: dict[str, str] = {}
    reused_baseline_from: str | None = None
    if prior is not None:
        if prior["manifest"].get("baseline") != manifest["baseline"]:
            raise ValueError("témoin incompatible : modèle, version Codex, configuration ou prompts différents")
        reused_baselines = {case["id"]: prior["responses"][case["id"]]["baseline"] for case in cases}
        if any(not isinstance(response, str) or not response.strip() for response in reused_baselines.values()):
            raise ValueError("réponse témoin absente ou invalide dans la preuve source")
        reused_baseline_from = prior.get("campaign_id", str(args.reuse_baseline_from))
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    campaign_id = args.campaign_id or f"{timestamp}-{args.respondent}"
    run_dir = RUNS_DIR / campaign_id
    evidence_dir = EVIDENCE_DIR / campaign_id
    # La provenance de témoins importés fait aussi partie de l'identité de la campagne.
    manifest["reused_baselines"] = (
        {"source": reused_baseline_from, "sha256": json_digest(reused_baselines)}
        if reused_baselines else None
    )
    prepare_campaign(run_dir, manifest, args.resume)
    responses: dict[str, dict[str, str]] = {}
    blinded: dict[str, dict[str, str]] = {}
    mappings: dict[str, dict[str, str]] = {}

    for case in cases:
        responses[case["id"]] = {}
        for condition in ("baseline", "treatment"):
            trace = run_dir / f"{case['id']}.{condition}.jsonl"
            prompt = respondent_prompt(case, condition, skill)
            if condition == "baseline" and case["id"] in reused_baselines:
                responses[case["id"]][condition] = reused_baselines[case["id"]]
            elif args.resume and trace.exists() and trace.stat().st_size:
                responses[case["id"]][condition] = extract_final_message(
                    trace.read_text(encoding="utf-8")
                )
            else:
                responses[case["id"]][condition] = run_codex(
                    prompt, args.respondent, trace
                )
        first, second = blind_order(case["id"])
        blinded[case["id"]] = {"A": responses[case["id"]][first], "B": responses[case["id"]][second]}
        mappings[case["id"]] = {first: "A", second: "B"}

    judgments: dict[str, dict[str, Any]] = {}
    for judge in args.judges:
        trace = run_dir / f"judge.{judge}.jsonl"
        raw = run_codex(judge_prompt(cases, blinded), judge, trace, SCHEMA_PATH)
        judgment = json.loads(raw)
        validate_judgment(cases, judgment)
        judgments[judge] = judgment

    summary = summarize(cases, mappings, judgments)
    evidence = {
        "schema_version": 2,
        "campaign_id": campaign_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "artifact_hashes": hashes,
        "manifest": manifest,
        "runner": {"python": sys.version.split()[0], "platform": platform.platform()},
        "models": {"respondent": args.respondent, "judges": args.judges},
        "reused_baseline_from": reused_baseline_from,
        "cases": cases,
        "responses": responses,
        "blind_mappings": mappings,
        "judgments": judgments,
        "summary": summary,
        "limitations": [
            "Une campagne sur un seul modèle répondant ne démontre pas une généralisation inter-modèles.",
            "Les juges sont des modèles OpenAI distincts, pas des évaluateurs humains.",
            "La campagne mesure le comportement, pas l'adoption utilisateur.",
        ],
    }
    write_json(evidence_dir / "evidence.json", evidence)
    print(json.dumps({"ok": True, "evidence": str(evidence_dir), **summary}, ensure_ascii=False))
    return 0 if summary["promotion_gate"] == "pass" else 2


def stale_artifacts(
    evidence: dict[str, Any],
    skill_path: Path = SKILL_PATH,
    cases_path: Path = CASES_PATH,
) -> list[dict[str, Any]]:
    """Compare les artefacts déclarés par la preuve à ceux du dépôt courant."""
    hashes = evidence["artifact_hashes"]
    current = {
        "skill_sha256": sha256_file(skill_path),
        "cases_sha256": sha256_file(cases_path),
    }
    stale: list[dict[str, Any]] = [
        {"artifact": name, "declared": hashes[name], "current": value}
        for name, value in current.items()
        if hashes[name] != value
    ]
    if evidence["cases"] != read_json(cases_path)["cases"]:
        stale.append({"artifact": "cases", "declared": "banque de cas de la preuve", "current": "banque de cas courante"})
    return stale


def verify(
    path: Path,
    *,
    strict: bool = True,
    skill_path: Path = SKILL_PATH,
    cases_path: Path = CASES_PATH,
) -> int:
    evidence = read_json(path / "evidence.json")
    hashes = evidence.get("artifact_hashes", {})
    if any(
        not isinstance(hashes.get(name), str)
        or len(hashes[name]) != 64
        or any(character not in "0123456789abcdef" for character in hashes[name])
        for name in ("skill_sha256", "cases_sha256")
    ):
        print(json.dumps({"ok": False, "error": "empreintes de preuve absentes ou invalides"}, ensure_ascii=False))
        return 1
    stale = stale_artifacts(evidence, skill_path, cases_path)
    if stale and strict:
        print(
            json.dumps(
                {"ok": False, "error": "artefacts de la preuve périmés par rapport au dépôt", "details": stale},
                ensure_ascii=False,
            )
        )
        return 1
    cases = evidence["cases"]
    judges = evidence["models"]["judges"]
    validate_judges(judges)
    judgments = evidence["judgments"]
    if set(judgments) != set(judges):
        raise ValueError("les verdicts ne couvrent pas exactement les juges déclarés")
    if evidence.get("schema_version") == 2:
        manifest = evidence["manifest"]
        if (manifest["artifact_hashes"] != hashes or manifest["judges"] != judges
                or manifest["baseline"]["respondent"] != evidence["models"]["respondent"]):
            raise ValueError("manifeste incohérent avec la preuve")
    summary = summarize(cases, evidence["blind_mappings"], judgments)
    if summary != evidence["summary"]:
        print(json.dumps({"ok": False, "error": "résumé incohérent"}, ensure_ascii=False))
        return 1
    report: dict[str, Any] = {"ok": True, **summary}
    if stale:
        report["stale_artifacts"] = stale
    print(json.dumps(report, ensure_ascii=False))
    return 0 if summary["promotion_gate"] == "pass" else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--respondent", default=DEFAULT_RESPONDENT)
    run_parser.add_argument("--judges", nargs="+", default=list(DEFAULT_JUDGES))
    run_parser.add_argument("--campaign-id")
    run_parser.add_argument(
        "--reuse-baseline-from",
        type=Path,
        help="Réutiliser les témoins d'une preuve dont la banque de cas est identique.",
    )
    run_parser.add_argument(
        "--resume",
        action="store_true",
        help="Réutiliser les traces de réponses non vides de la campagne.",
    )
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("evidence_dir", type=Path)
    verify_parser.add_argument(
        "--allow-stale",
        action="store_true",
        help="Signaler les artefacts périmés en avertissement au lieu d'échouer.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return execute(args) if args.command == "run" else verify(args.evidence_dir, strict=not args.allow_stale)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
