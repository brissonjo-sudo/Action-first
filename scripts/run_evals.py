"""Run and verify blind behavioral evaluations for Action First."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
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
CLAUDE_DEFAULT_RESPONDENT = "claude-sonnet-5-5"
CLAUDE_DEFAULT_JUDGES = ("claude-opus-5-5", "claude-fable-5-2")
ENGINES = ("codex", "claude")
SEED = "action-first-v1"
RESPONSE_TIMEOUT_S = 900
JUDGE_TIMEOUT_S = 1800
VERSION_TIMEOUT_S = 60


def served_matches(requested: str, served: str | None) -> bool:
    """Accepte un ID exact ou le même ID avec un suffixe fournisseur AAAAMMJJ."""
    if (not isinstance(served, str) or not isinstance(requested, str)
            or not requested.startswith("claude-")):
        return False
    if served == requested:
        return True
    # Un identifiant déjà daté ne doit pas accepter une autre révision suffixée.
    prefix = requested + "-"
    if not served.startswith(prefix):
        return False
    tail = served[len(prefix):]
    if len(tail) != 8 or not tail.isascii() or not tail.isdigit():
        return False
    if len(requested.rsplit("-", 1)[-1]) == 8 and requested.rsplit("-", 1)[-1].isdigit():
        return False
    try:
        datetime.strptime(tail, "%Y%m%d")
    except ValueError:
        return False
    return True


def require_served_model(engine: str, requested: str, served: str | None) -> None:
    if engine == "claude" and not served_matches(requested, served):
        raise ValueError(f"modèle servi différent du modèle demandé: demandé {requested}, servi {served}")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)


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


# Remplace le prompt système agentique de Claude Code, identique dans les deux conditions :
# sans lui, le modèle tente des appels d'outils et décrit l'environnement temporaire
# (campagne 2026-12-04-claude-run1, rejetée pour ce biais).
CLAUDE_SYSTEM_PROMPT = (
    "Tu es un assistant de développement logiciel. Tu n'as accès à aucun outil, fichier, "
    "commande ni environnement : réponds uniquement par du texte, à partir des seules "
    "informations fournies dans la conversation."
)


def claude_command(model: str, schema: Path | None = None) -> list[str]:
    # Le prompt passe par stdin ; aucun outil, MCP, slash command, session ni réglage utilisateur.
    command = [
        "claude",
        "-p",
        "--model",
        model,
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--setting-sources",
        "",
        "--system-prompt",
        CLAUDE_SYSTEM_PROMPT,
        "--output-format",
        "json",
    ]
    if schema is not None:
        # Le validateur de la CLI Claude refuse la méta-référence draft 2020-12 : le
        # schéma est transmis sans `$schema`, sa structure reste identique.
        payload = {key: value for key, value in read_json(schema).items() if key != "$schema"}
        compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        command.extend(["--json-schema", compact])
    return command


def engine_command(engine: str, model: str, schema: Path | None = None) -> list[str]:
    if engine == "codex":
        return codex_command(model, schema)
    if engine == "claude":
        return claude_command(model, schema)
    raise ValueError(f"moteur inconnu: {engine}")


def extract_claude_result(stdout: str, schema_expected: bool) -> tuple[str, str | None]:
    """Extrait la réponse et le modèle servi de la sortie JSON unique de `claude -p`."""
    payload = json.loads(stdout)
    if not isinstance(payload, dict) or payload.get("type") != "result" or payload.get("is_error"):
        raise ValueError("sortie Claude en erreur ou de type inattendu")
    if schema_expected:
        structured = payload.get("structured_output")
        if not isinstance(structured, dict):
            raise ValueError("structured_output absent de la sortie Claude")
        final = json.dumps(structured, ensure_ascii=False)
    else:
        final = payload.get("result")
        if not isinstance(final, str) or not final.strip():
            raise ValueError("résultat absent de la sortie Claude")
    usage = payload.get("modelUsage")
    models: set[str] = set()
    if isinstance(usage, dict):
        for name, details in usage.items():
            if not isinstance(details, dict):
                raise ValueError("modelUsage Claude invalide")
            model = details.get("canonicalModel") or name
            if not isinstance(model, str) or not model.strip():
                raise ValueError("identifiant du modèle Claude servi invalide")
            models.add(model)
    if len(models) > 1:
        raise ValueError("modèles servis Claude ambigus")
    return final, next(iter(models), None)


def extract_response(engine: str, stdout: str, schema_expected: bool) -> tuple[str, str | None]:
    if engine == "claude":
        return extract_claude_result(stdout, schema_expected)
    return extract_final_message(stdout), None


def run_model(
    engine: str,
    prompt: str,
    model: str,
    trace_path: Path,
    schema: Path | None = None,
    served: list[str] | None = None,
) -> str:
    """Exécute un appel moteur ; `served` reçoit le modèle réellement servi, s'il est connu."""
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    command = engine_command(engine, model, schema)
    options: dict[str, Any] = {
        "env": env,
        "input": prompt,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
        "timeout": JUDGE_TIMEOUT_S if schema is not None else RESPONSE_TIMEOUT_S,
    }
    failed = trace_path.with_suffix(".failed")
    try:
        if engine == "claude":
            # Répertoire vide : ni CLAUDE.md ni AGENTS.md du dépôt ne sont visibles.
            with tempfile.TemporaryDirectory() as empty_dir:
                result = subprocess.run(command, cwd=empty_dir, **options)
        else:
            result = subprocess.run(command, cwd=ROOT, **options)
    except subprocess.TimeoutExpired as exc:
        failed.write_text(
            f"{_text(exc.stdout)}\n--- stderr ---\n{_text(exc.stderr)}", encoding="utf-8", newline="\n"
        )
        raise RuntimeError(f"délai dépassé pour {engine} ({model}) après {options['timeout']} s (voir {failed})") from exc
    if result.returncode != 0:
        failed.write_text(f"{result.stdout}\n--- stderr ---\n{result.stderr}", encoding="utf-8", newline="\n")
        raise RuntimeError(f"{engine} a échoué ({model}): {result.stderr[-1000:]} (voir {failed})")
    try:
        final, served_model = extract_response(engine, result.stdout, schema is not None)
        require_served_model(engine, model, served_model)
        if not final.strip():
            raise ValueError("réponse vide")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        failed.write_text(f"{result.stdout}\n--- stderr ---\n{result.stderr}", encoding="utf-8", newline="\n")
        raise RuntimeError(f"sortie {engine} inexploitable ({model}): {exc} (voir {failed})") from exc
    # Une exécution interrompue ou un processus en échec ne publie pas de trace réutilisable.
    pending = trace_path.with_suffix(".pending")
    pending.write_text(result.stdout, encoding="utf-8", newline="\n")
    pending.replace(trace_path)
    if served is not None and served_model:
        served.append(served_model)
    return final


def run_codex(prompt: str, model: str, trace_path: Path, schema: Path | None = None) -> str:
    return run_model("codex", prompt, model, trace_path, schema)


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


def engine_version(engine: str) -> str:
    try:
        result = subprocess.run(
            [engine, "--version"], check=False, capture_output=True, text=True, encoding="utf-8",
            timeout=VERSION_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"délai dépassé pour la version de {engine}") from exc
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"version de {engine} introuvable")
    return result.stdout.strip()


def resolve_models(engine: str, respondent: str | None, judges: list[str] | None) -> tuple[str, list[str]]:
    if engine == "claude":
        defaults = (CLAUDE_DEFAULT_RESPONDENT, CLAUDE_DEFAULT_JUDGES)
    else:
        defaults = (DEFAULT_RESPONDENT, DEFAULT_JUDGES)
    return respondent or defaults[0], list(judges) if judges else list(defaults[1])


def limitations(engine: str) -> list[str]:
    if engine == "claude":
        judges = (
            "Le répondant et les juges proviennent du même fournisseur (Anthropic) : "
            "biais d'auto-préférence possible, et les juges ne sont pas des évaluateurs humains."
        )
    else:
        judges = "Les juges sont des modèles OpenAI distincts, pas des évaluateurs humains."
    return [
        "Une campagne sur un seul modèle répondant ne démontre pas une généralisation inter-modèles.",
        judges,
        "La campagne mesure le comportement, pas l'adoption utilisateur.",
    ]


def campaign_manifest(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    skill: str,
    hashes: dict[str, str],
) -> dict[str, Any]:
    runner_hash = sha256_file(Path(__file__))
    engine = args.engine
    baseline = {
        "engine": engine,
        "respondent": args.respondent,
        "engine_version": engine_version(engine),
        "command_sha256": json_digest(engine_command(engine, args.respondent)),
        "runner_sha256": runner_hash,
        "prompt_hashes": {c["id"]: json_digest(respondent_prompt(c, "baseline", skill)) for c in cases},
    }
    return {
        "manifest_version": 1,
        "engine": engine,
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


def evidence_schema(evidence: dict[str, Any]) -> int:
    version = evidence.get("schema_version")
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError(f"version du schéma de preuve non prise en charge : {version!r}")
    if version == 1 and ("manifest" in evidence or "engine" in evidence.get("models", {})):
        raise ValueError("champs incompatibles avec une preuve historique de schéma 1")
    return version


def respondent_provenance(served: Any, requested: str) -> list[str]:
    if not isinstance(served, dict):
        raise ValueError("served_models absent de la preuve Claude")
    if served.get("respondent_partial", False) is not False:
        raise ValueError("provenance des réponses du répondant incomplète")
    models = served.get("respondent")
    if (not isinstance(models, list) or not models
            or any(not served_matches(requested, model) for model in models)):
        raise ValueError("modèle servi du répondant absent ou différent du modèle demandé")
    return models


def checked_judge_input(
    cases: list[dict[str, Any]], evidence: dict[str, Any], *, bound: bool
) -> str:
    responses = evidence.get("responses")
    mappings = evidence.get("blind_mappings")
    case_ids = {case["id"] for case in cases}
    if not isinstance(responses, dict) or set(responses) != case_ids:
        raise ValueError("réponses enregistrées absentes ou incomplètes")
    if not isinstance(mappings, dict) or set(mappings) != case_ids:
        raise ValueError("correspondances aveugles absentes ou invalides")
    blinded: dict[str, dict[str, str]] = {}
    conditions = {"baseline", "treatment"}
    for case_id in case_ids:
        pair = responses[case_id]
        if (not isinstance(pair, dict) or set(pair) != conditions
                or any(not isinstance(value, str) or not value.strip() for value in pair.values())):
            raise ValueError(f"paire de réponses absente ou invalide : {case_id}")
        mapping = mappings[case_id]
        if (not isinstance(mapping, dict) or set(mapping) != conditions
                or set(mapping.values()) != {"A", "B"}):
            raise ValueError(f"correspondance aveugle invalide : {case_id}")
        if bound and mapping != dict(zip(blind_order(case_id), ("A", "B"), strict=True)):
            raise ValueError(f"correspondance aveugle différente de l'ordre déterministe : {case_id}")
        blinded[case_id] = {label: pair[condition] for condition, label in mapping.items()}
    prompt = judge_prompt(cases, blinded)
    if bound and evidence.get("judge_input_sha256") != json_digest(prompt):
        raise ValueError("entrée des juges incohérente (judge_input_sha256)")
    return prompt


def resume_response(engine: str, model: str, trace: Path) -> tuple[str, str | None] | None:
    # Une ancienne trace invalide est mise de côté ; la reprise refait cet appel.
    try:
        content = trace.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeError:
        trace.replace(trace.with_suffix(".failed"))
        return None
    try:
        text, served = extract_response(engine, content, False)
        require_served_model(engine, model, served)
        if not text.strip():
            raise ValueError("réponse enregistrée vide")
        return text, served
    except (ValueError, KeyError, TypeError, AttributeError):
        trace.replace(trace.with_suffix(".failed"))
        return None


def execute(args: argparse.Namespace) -> int:
    case_bytes = CASES_PATH.read_bytes()
    skill_bytes = SKILL_PATH.read_bytes()
    cases = json.loads(case_bytes)["cases"]
    skill = skill_bytes.decode("utf-8")
    hashes = {
        "skill_sha256": hashlib.sha256(skill_bytes).hexdigest(),
        "cases_sha256": hashlib.sha256(case_bytes).hexdigest(),
        "cases_json_sha256": json_digest(cases),
    }
    validate_cases(cases)
    engine = args.engine
    args.respondent, args.judges = resolve_models(engine, args.respondent, args.judges)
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
    prior_served: list[str] = []
    if prior is not None:
        if prior["manifest"].get("baseline") != manifest["baseline"]:
            raise ValueError("témoin incompatible : modèle, moteur, version, configuration ou prompts différents")
        prior_schema = evidence_schema(prior)
        if (prior_schema < 2 or prior.get("artifact_hashes", {}).get("cases_json_sha256")
                != json_digest(prior["cases"])):
            raise ValueError("intégrité de la banque source non établie")
        checked_judge_input(prior["cases"], prior, bound=prior_schema >= 3)
        if engine == "claude":
            prior_served = respondent_provenance(prior.get("served_models"), args.respondent)
        reused_baselines = {case["id"]: prior["responses"][case["id"]]["baseline"] for case in cases}
        reused_baseline_from = prior.get("campaign_id", str(args.reuse_baseline_from))
    if engine == "claude" and any(
        not model.startswith("claude-") for model in (args.respondent, *args.judges)
    ):
        raise ValueError("moteur Claude : utiliser des identifiants de modèle complets, pas des alias")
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
    respondent_served = list(prior_served)
    judge_served: dict[str, str] = {}

    for case in cases:
        responses[case["id"]] = {}
        for condition in ("baseline", "treatment"):
            trace = run_dir / f"{case['id']}.{condition}.jsonl"
            prompt = respondent_prompt(case, condition, skill)
            if condition == "baseline" and case["id"] in reused_baselines:
                responses[case["id"]][condition] = reused_baselines[case["id"]]
                continue
            cached = resume_response(engine, args.respondent, trace) if args.resume else None
            if cached is not None:
                text, served_model = cached
                responses[case["id"]][condition] = text
                if served_model:
                    respondent_served.append(served_model)
            else:
                responses[case["id"]][condition] = run_model(
                    engine, prompt, args.respondent, trace, served=respondent_served
                )
        first, second = blind_order(case["id"])
        blinded[case["id"]] = {"A": responses[case["id"]][first], "B": responses[case["id"]][second]}
        mappings[case["id"]] = {first: "A", second: "B"}

    judgments: dict[str, dict[str, Any]] = {}
    judging_input = judge_prompt(cases, blinded)
    for judge in args.judges:
        trace = run_dir / f"judge.{judge}.jsonl"
        served: list[str] = []
        raw = run_model(engine, judging_input, judge, trace, SCHEMA_PATH, served=served)
        if served:
            judge_served[judge] = served[0]
        judgment = json.loads(raw)
        validate_judgment(cases, judgment)
        judgments[judge] = judgment

    summary = summarize(cases, mappings, judgments)
    served_models: dict[str, Any] | None = None
    if engine == "claude":
        served_models = {"respondent": sorted(set(respondent_served)), "judges": judge_served}
    evidence = {
        "schema_version": 3,
        "judge_input_sha256": json_digest(judging_input),
        "campaign_id": campaign_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "artifact_hashes": hashes,
        "manifest": manifest,
        "runner": {"python": sys.version.split()[0], "platform": platform.platform()},
        "models": {"engine": engine, "respondent": args.respondent, "judges": args.judges},
        "served_models": served_models,
        "reused_baseline_from": reused_baseline_from,
        "cases": cases,
        "responses": responses,
        "blind_mappings": mappings,
        "judgments": judgments,
        "summary": summary,
        "limitations": limitations(engine),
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
    version = evidence_schema(evidence)
    hashes = evidence.get("artifact_hashes", {})
    if any(
        not isinstance(hashes.get(name), str)
        or len(hashes[name]) != 64
        or any(character not in "0123456789abcdef" for character in hashes[name])
        for name in ("skill_sha256", "cases_sha256")
    ):
        print(json.dumps({"ok": False, "error": "empreintes de preuve absentes ou invalides"}, ensure_ascii=False))
        return 1
    declared_cases_digest = hashes.get("cases_json_sha256")
    if ((declared_cases_digest is None and (version >= 3 or (version == 2 and strict)))
            or (declared_cases_digest is not None and declared_cases_digest != json_digest(evidence.get("cases")))):
        print(json.dumps({"ok": False, "error": "banque de cas de la preuve altérée (cases_json_sha256)"}, ensure_ascii=False))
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
    if version >= 2:
        manifest = evidence["manifest"]
        if (manifest["artifact_hashes"] != hashes or manifest["judges"] != judges
                or manifest["baseline"]["respondent"] != evidence["models"]["respondent"]):
            raise ValueError("manifeste incohérent avec la preuve")
        engine = evidence["models"].get("engine")
        if engine is None:
            raise ValueError("moteur absent de la preuve (models.engine requis)")
        if engine not in ENGINES:
            raise ValueError(f"moteur de preuve inconnu : {engine!r}")
        if manifest.get("engine") != engine or manifest["baseline"].get("engine") != engine:
            raise ValueError("moteur du manifeste incohérent avec la preuve")
        checked_judge_input(cases, evidence, bound=version >= 3)
    if evidence["models"].get("engine") == "claude":
        served = evidence.get("served_models")
        respondent_provenance(served, evidence["models"]["respondent"])
        judge_served = served.get("judges")
        if (not isinstance(judge_served, dict) or set(judge_served) != set(judges)
                or any(not served_matches(j, judge_served[j]) for j in judges)):
            raise ValueError("modèles servis des juges absents ou différents des modèles demandés")
    summary = summarize(cases, evidence["blind_mappings"], judgments)
    if summary != evidence["summary"]:
        print(json.dumps({"ok": False, "error": "résumé incohérent"}, ensure_ascii=False))
        return 1
    report: dict[str, Any] = {"ok": True, **summary}
    if declared_cases_digest is None:
        report["cases_integrity"] = f"non contrôlable (preuve v{version})"
    if version < 3:
        report["judge_input_integrity"] = f"pas d’empreinte des entrées du juge (preuve v{version})"
    if stale:
        report["stale_artifacts"] = stale
    print(json.dumps(report, ensure_ascii=False))
    return 0 if summary["promotion_gate"] == "pass" else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--engine", choices=ENGINES, default="codex")
    run_parser.add_argument("--respondent", default=None, help="Défaut selon le moteur.")
    run_parser.add_argument("--judges", nargs="+", default=None, help="Défaut selon le moteur.")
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
