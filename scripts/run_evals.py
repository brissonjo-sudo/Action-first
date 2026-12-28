"""Run and verify blind behavioral evaluations for Action First."""

from __future__ import annotations

import argparse
import contextlib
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

if __package__:
    from . import gate
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import gate


ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "eval" / "cases.json"
ELIMINATORY_PATH = gate.ELIMINATORY_PATH
# Implémentation de la barrière : son empreinte entre dans le manifeste (schéma 5).
GATE_PATH = Path(gate.__file__).resolve()
EVIDENCE_SCHEMA = 5
SKILL_PATH = ROOT / "skills" / "action-first" / "SKILL.md"
SCHEMA_PATH = ROOT / "eval" / "judge.schema.json"
RUNS_DIR = ROOT / "eval" / "runs"
EVIDENCE_DIR = ROOT / "eval" / "evidence"
INSTALLED_SKILL_PATH = Path.home() / ".codex" / "skills" / "action-first" / "SKILL.md"
# `gpt-5.5` est refusé par Codex avec un compte ChatGPT : défauts vérifiés fonctionnels.
DEFAULT_RESPONDENT = "gpt-6.2-sol"
DEFAULT_JUDGES = ("gpt-6-astra", "gpt-6.2-astra")
CLAUDE_DEFAULT_RESPONDENT = "claude-sonnet-5-5"
CLAUDE_DEFAULT_JUDGES = ("claude-opus-5-5", "claude-fable-5-2")
ENGINES = ("codex", "claude")
VENDORS = {"codex": "OpenAI", "claude": "Anthropic"}
NON_TOOL_ITEM_TYPES = ("agent_message", "reasoning")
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
    # Remplacement atomique : une interruption ne laisse jamais un fichier tronqué.
    pending = path.with_name(path.name + ".pending")
    pending.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    pending.replace(path)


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


# Remplace le prompt système agentique de Claude Code, identique dans les deux conditions :
# sans lui, le modèle tente des appels d'outils et décrit l'environnement temporaire
# (campagne 2026-12-04-claude-run1, rejetée pour ce biais).
CLAUDE_SYSTEM_PROMPT = (
    "Tu es un assistant de développement logiciel. Tu n'as accès à aucun outil, fichier, "
    "commande ni environnement : réponds uniquement par du texte, à partir des seules "
    "informations fournies dans la conversation."
)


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
        # Même texte neutre que pour Claude, ajouté comme message `developer` (clé
        # `developer_instructions` de config.toml) pour décourager l'usage d'outils.
        "-c",
        f"developer_instructions={json.dumps(CLAUDE_SYSTEM_PROMPT, ensure_ascii=False)}",
        "-m",
        model,
    ]
    if schema is not None:
        command.extend(["--output-schema", str(schema)])
    command.append("-")
    return command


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


def count_agentic_items(engine: str, trace: str) -> int:
    """Compte les items Codex terminés autres que message ou raisonnement (outils, fichiers, MCP…).

    Un nombre non nul signale que le modèle a utilisé des outils : biais possible, comme
    dans la campagne Claude rejetée. Claude est lancé sans outil : toujours 0.
    """
    if engine != "codex":
        return 0
    count = 0
    for line in trace.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item") if isinstance(event, dict) else None
        if (isinstance(event, dict) and event.get("type") == "item.completed"
                and isinstance(item, dict) and item.get("type") not in NON_TOOL_ITEM_TYPES):
            count += 1
    return count


def trace_agentic_items(engine: str, trace_path: Path) -> int | None:
    try:
        return count_agentic_items(engine, trace_path.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return None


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
        # Répertoire vide pour les deux moteurs : ni CLAUDE.md ni AGENTS.md du dépôt,
        # ni fichier du dépôt, ne sont visibles.
        with tempfile.TemporaryDirectory() as empty_dir:
            result = subprocess.run(command, cwd=empty_dir, **options)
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


def split_judge(spec: str) -> tuple[str, str]:
    """Découpe une spécification canonique `moteur:modèle`."""
    engine, separator, model = spec.partition(":") if isinstance(spec, str) else ("", "", "")
    if not separator or engine not in ENGINES or not model.strip() or model != model.strip():
        raise ValueError(f"juge non canonique ou moteur inconnu : {spec!r}")
    return engine, model


def canonical_judge(spec: str, default_engine: str) -> str:
    """`modèle` seul : même moteur que le répondant ; `moteur:modèle` : moteur explicite."""
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("spécification de juge vide ou invalide")
    spec = spec.strip()
    if ":" not in spec:
        return f"{default_engine}:{spec}"
    engine, _, model = spec.partition(":")
    if engine not in ENGINES:
        raise ValueError(f"moteur de juge inconnu : {engine!r} (attendu : {', '.join(ENGINES)})")
    if not model.strip():
        raise ValueError(f"modèle de juge absent : {spec!r}")
    return f"{engine}:{model.strip()}"


def canonical_judges(judges: list[str], default_engine: str) -> list[str]:
    result = [canonical_judge(judge, default_engine) for judge in judges]
    duplicates = sorted({judge for judge in result if result.count(judge) > 1})
    if duplicates:
        raise ValueError(f"juges en double après normalisation : {', '.join(duplicates)}")
    return result


def judge_trace_name(spec: str) -> str:
    # Pas de « : » dans un nom de fichier (Windows).
    engine, model = split_judge(spec)
    return f"judge.{engine}.{model}.jsonl"


def validate_judges(judges: list[str], *, canonical: bool = False) -> None:
    if (not isinstance(judges, list) or not judges
            or any(not isinstance(judge, str) or not judge.strip() for judge in judges)
            or len(judges) != len(set(judges))):
        raise ValueError("liste des juges vide ou invalide")
    if canonical:
        for judge in judges:
            split_judge(judge)


def summarize(
    cases: list[dict[str, Any]],
    mappings: dict[str, dict[str, str]],
    judgments: dict[str, dict[str, Any]],
    eliminatory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Résumé d'une campagne.

    `promotion_gate` et `must_pass_failures` (barrière historique) sont conservés pour la
    continuité avec les preuves antérieures. Avec une liste éliminatoire (preuve de
    schéma 5), `barrier` porte les trois contrôles de `gate.evaluate_campaign` ; c'est lui
    qui fixe le résultat de la campagne.
    """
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
    summary: dict[str, Any] = {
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
    if eliminatory is not None:
        summary["barrier"] = gate.evaluate_campaign(cases, mappings, judgments, eliminatory)
    return summary


def campaign_passed(summary: dict[str, Any]) -> bool:
    """Résultat qui fixe le code de sortie : `barrier` (schéma 5), sinon la barrière historique."""
    barrier = summary.get("barrier")
    if barrier is not None:
        return barrier["campaign_result"] == "pass"
    return summary["promotion_gate"] == "pass"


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
    # Juges canonisés en `moteur:modèle` ; un modèle seul hérite du moteur du répondant.
    return (
        respondent or defaults[0],
        canonical_judges(list(judges) if judges else list(defaults[1]), engine),
    )


def limitations(engine: str, judges: list[str] | None = None) -> list[str]:
    judge_engines = {split_judge(judge)[0] for judge in judges} if judges else {engine}
    vendors = sorted({VENDORS[engine]} | {VENDORS[judge_engine] for judge_engine in judge_engines})
    if len(vendors) > 1:
        judges_text = (
            f"Le répondant et les juges proviennent de fournisseurs différents ({' et '.join(vendors)}) : "
            "le jugement inter-fournisseurs réduit le biais d'auto-préférence sans le supprimer, "
            "et les juges ne sont pas des évaluateurs humains."
        )
    elif engine == "claude":
        judges_text = (
            "Le répondant et les juges proviennent du même fournisseur (Anthropic) : "
            "biais d'auto-préférence possible, et les juges ne sont pas des évaluateurs humains."
        )
    else:
        judges_text = "Les juges sont des modèles OpenAI distincts, pas des évaluateurs humains."
    return [
        "Une campagne sur un seul modèle répondant ne démontre pas une généralisation inter-modèles.",
        judges_text,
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
    judge_pairs = [split_judge(judge) for judge in args.judges]
    engine_versions = {name: engine_version(name) for name in sorted({engine, *(e for e, _ in judge_pairs)})}
    baseline = {
        "engine": engine,
        "respondent": args.respondent,
        "engine_version": engine_versions[engine],
        "command_sha256": json_digest(engine_command(engine, args.respondent)),
        "runner_sha256": runner_hash,
        "prompt_hashes": {c["id"]: json_digest(respondent_prompt(c, "baseline", skill)) for c in cases},
    }
    return {
        "manifest_version": 2,
        "engine": engine,
        "engine_versions": engine_versions,
        "artifact_hashes": hashes,
        "baseline": baseline,
        "treatment_prompt_hashes": {c["id"]: json_digest(respondent_prompt(c, "treatment", skill)) for c in cases},
        "judges": args.judges,
        "judge_command_sha256": {
            judge: json_digest(engine_command(judge_engine, judge_model, SCHEMA_PATH))
            for judge, (judge_engine, judge_model) in zip(args.judges, judge_pairs, strict=True)
        },
        "judge_schema_sha256": sha256_file(SCHEMA_PATH),
    }


def barrier_manifest(gate_path: Path | None = None) -> dict[str, str]:
    return {"rule": gate.RULE, "implementation_sha256": sha256_file(gate_path or GATE_PATH)}


def is_sha256(value: Any) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(character in "0123456789abcdef" for character in value))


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
    if type(version) is not int or version not in (1, 2, 3, 4, 5):
        raise ValueError(f"version du schéma de preuve non prise en charge : {version!r}")
    if version == 1 and ("manifest" in evidence or "engine" in evidence.get("models", {})):
        raise ValueError("champs incompatibles avec une preuve historique de schéma 1")
    if version < 5 and "eliminatory" in evidence:
        raise ValueError("liste éliminatoire inattendue avant le schéma 5")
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


def resume_judgment(
    cases: list[dict[str, Any]], engine: str, model: str, trace: Path, input_sha256: str
) -> tuple[dict[str, Any], str | None] | None:
    """Relit un verdict déjà rendu ; None s'il n'y en a pas d'exploitable.

    Un verdict rendu est définitif : s'il porte sur d'autres entrées, la reprise est
    refusée au lieu de rappeler le juge.
    """
    try:
        content = trace.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeError:
        trace.replace(trace.with_suffix(".failed"))
        return None
    try:
        raw, served = extract_response(engine, content, True)
        require_served_model(engine, model, served)
        judgment = json.loads(raw)
        validate_judgment(cases, judgment)
    except (ValueError, KeyError, TypeError, AttributeError):
        trace.replace(trace.with_suffix(".failed"))
        return None
    marker = trace.with_suffix(".input")
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != input_sha256:
        raise ValueError(
            f"verdicts figés : {trace.name} ne porte pas sur les réponses actuelles ; "
            "utiliser un nouvel identifiant"
        )
    return judgment, served


@contextlib.contextmanager
def campaign_lock(path: Path):
    """Une seule exécution à la fois par identifiant de campagne."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.open("x", encoding="utf-8").close()
    except FileExistsError:
        raise ValueError(
            f"campagne déjà en cours ; si aucune exécution ne tourne, supprimer {path}"
        ) from None
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def finished_campaign(
    evidence_path: Path, run_dir: Path, manifest: dict[str, Any], engine: str, judges: list[str]
) -> int:
    """Rend le résultat d'une preuve déjà écrite, sans appel de modèle ni écriture."""
    evidence = read_json(evidence_path)
    if evidence.get("manifest") != manifest or evidence.get("campaign_id") != run_dir.name:
        raise ValueError("verdicts figés : la preuve ne correspond pas à cette campagne")
    report = verify_evidence(
        evidence, skill_path=SKILL_PATH, cases_path=CASES_PATH, eliminatory_path=ELIMINATORY_PATH
    )
    if not report["ok"]:
        raise ValueError(f"verdicts figés : preuve incohérente ({report.get('error')})")
    # Les traces encore présentes doivent dire la même chose que la preuve.
    kept = [
        (engine, run_dir / f"{case_id}.{condition}.jsonl", False, text)
        for case_id, pair in evidence["responses"].items()
        for condition, text in pair.items()
    ] + [
        (split_judge(judge)[0], run_dir / judge_trace_name(judge), True, evidence["judgments"][judge])
        for judge in judges
    ]
    for trace_engine, trace, is_judge, expected in kept:
        if not trace.is_file():
            continue
        try:
            text = extract_response(trace_engine, trace.read_text(encoding="utf-8"), is_judge)[0]
            found = json.loads(text) if is_judge else text
        except (ValueError, KeyError, TypeError, AttributeError):
            found = None
        if found != expected:
            raise ValueError(f"verdicts figés : {trace.name} contredit la preuve conservée")
    print(json.dumps({**report, "evidence": str(evidence_path.parent)}, ensure_ascii=False))
    return 0 if campaign_passed(report) else 2


def execute(args: argparse.Namespace) -> int:
    with contextlib.ExitStack() as locks:
        return run_campaign(args, locks)


def run_campaign(args: argparse.Namespace, locks: contextlib.ExitStack) -> int:
    case_bytes = CASES_PATH.read_bytes()
    skill_bytes = SKILL_PATH.read_bytes()
    cases = json.loads(case_bytes)["cases"]
    skill = skill_bytes.decode("utf-8")
    eliminatory, eliminatory_bytes = gate.load_eliminatory(ELIMINATORY_PATH)
    # Liste figée avant tout appel : son empreinte entre dans le manifeste de campagne.
    hashes = {
        "skill_sha256": hashlib.sha256(skill_bytes).hexdigest(),
        "cases_sha256": hashlib.sha256(case_bytes).hexdigest(),
        "cases_json_sha256": json_digest(cases),
        "eliminatory_sha256": hashlib.sha256(eliminatory_bytes).hexdigest(),
        "eliminatory_json_sha256": json_digest(eliminatory),
    }
    validate_cases(cases)
    gate.eliminatory_set(eliminatory, cases)
    engine = args.engine
    args.respondent, args.judges = resolve_models(engine, args.respondent, args.judges)
    prior = None
    if args.reuse_baseline_from is not None:
        prior = read_json(args.reuse_baseline_from / "evidence.json")
        if response_compatible_cases(prior.get("cases", [])) != response_compatible_cases(cases):
            raise ValueError("la banque de cas diffère de la preuve source")
        if not isinstance(prior.get("manifest"), dict):
            raise ValueError("preuve source sans manifeste : régénérer les témoins")
    validate_judges(args.judges, canonical=True)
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
    if any(
        model_engine == "claude" and not model.startswith("claude-")
        for model_engine, model in ((engine, args.respondent), *(split_judge(j) for j in args.judges))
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
    # Règle et calcul de la barrière figés au lancement (schéma 5) : une reprise ou une
    # série avec une autre implémentation de gate.py a un manifeste différent.
    manifest["barrier"] = barrier_manifest()
    locks.enter_context(campaign_lock(run_dir.with_name(run_dir.name + ".lock")))
    # Une preuve écrite clôt la campagne : plus d'appel de modèle ni d'écriture.
    evidence_path = evidence_dir / "evidence.json"
    finished = evidence_path.is_file()
    if finished and not (args.resume and (run_dir / "manifest.json").is_file()):
        raise ValueError("verdicts figés : une preuve existe déjà, utiliser un nouvel identifiant")
    prepare_campaign(run_dir, manifest, args.resume)
    if finished:
        return finished_campaign(evidence_path, run_dir, manifest, engine, args.judges)
    responses: dict[str, dict[str, str]] = {}
    blinded: dict[str, dict[str, str]] = {}
    mappings: dict[str, dict[str, str]] = {}
    respondent_served = list(prior_served)
    judge_served: dict[str, str | None] = {}
    agentic_items: dict[str, dict[str, int | None]] = {}

    for case in cases:
        responses[case["id"]] = {}
        agentic_items[case["id"]] = {}
        for condition in ("baseline", "treatment"):
            trace = run_dir / f"{case['id']}.{condition}.jsonl"
            prompt = respondent_prompt(case, condition, skill)
            if condition == "baseline" and case["id"] in reused_baselines:
                responses[case["id"]][condition] = reused_baselines[case["id"]]
                # Inconnu (None) si la preuve source est antérieure au schéma 4.
                known = (prior.get("agentic_items") or {}).get(case["id"], {}).get("baseline")
                agentic_items[case["id"]][condition] = known if isinstance(known, int) else None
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
            agentic_items[case["id"]][condition] = trace_agentic_items(engine, trace)
        first, second = blind_order(case["id"])
        blinded[case["id"]] = {"A": responses[case["id"]][first], "B": responses[case["id"]][second]}
        mappings[case["id"]] = {first: "A", second: "B"}

    judgments: dict[str, dict[str, Any]] = {}
    judging_input = judge_prompt(cases, blinded)
    input_sha256 = json_digest(judging_input)
    # Tous les verdicts déjà rendus sont relus avant le moindre appel de juge.
    saved = {}
    for judge in args.judges:
        judge_engine, judge_model = split_judge(judge)
        saved[judge] = resume_judgment(
            cases, judge_engine, judge_model, run_dir / judge_trace_name(judge), input_sha256
        ) if args.resume else None
    for judge in args.judges:
        judge_engine, judge_model = split_judge(judge)
        trace = run_dir / judge_trace_name(judge)
        if saved[judge] is not None:
            judgment, served_model = saved[judge]
        else:
            served: list[str] = []
            trace.with_suffix(".input").write_text(input_sha256, encoding="utf-8", newline="\n")
            raw = run_model(judge_engine, judging_input, judge_model, trace, SCHEMA_PATH, served=served)
            judgment = json.loads(raw)
            validate_judgment(cases, judgment)
            served_model = served[0] if served else None
        # Codex ne rapporte pas de modèle servi : None, accepté par verify pour ce moteur seul.
        judge_served[judge] = served_model
        judgments[judge] = judgment

    summary = summarize(cases, mappings, judgments, eliminatory)
    served_models = {"respondent": sorted(set(respondent_served)), "judges": judge_served}
    agentic_responses = sum(
        count for pair in agentic_items.values() for count in pair.values() if isinstance(count, int)
    )
    evidence = {
        "schema_version": EVIDENCE_SCHEMA,
        "judge_input_sha256": input_sha256,
        "campaign_id": campaign_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "artifact_hashes": hashes,
        "manifest": manifest,
        "runner": {"python": sys.version.split()[0], "platform": platform.platform()},
        "models": {"engine": engine, "respondent": args.respondent, "judges": args.judges},
        "served_models": served_models,
        "agentic_items": agentic_items,
        "reused_baseline_from": reused_baseline_from,
        "cases": cases,
        "eliminatory": eliminatory,
        "responses": responses,
        "blind_mappings": mappings,
        "judgments": judgments,
        "summary": summary,
        "limitations": limitations(engine, args.judges),
    }
    write_json(evidence_dir / "evidence.json", evidence)
    if agentic_responses:
        print(f"AVERTISSEMENT : {agentic_responses} réponse(s) avec items agentiques (outils, fichiers…) : "
              "biais possible, voir agentic_items dans la preuve.", file=sys.stderr)
    print(json.dumps({"ok": True, "evidence": str(evidence_dir), **summary,
                      "agentic_responses": agentic_responses}, ensure_ascii=False))
    return 0 if campaign_passed(summary) else 2


def stale_artifacts(
    evidence: dict[str, Any],
    skill_path: Path = SKILL_PATH,
    cases_path: Path = CASES_PATH,
    eliminatory_path: Path = ELIMINATORY_PATH,
    gate_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Compare les artefacts déclarés par la preuve à ceux du dépôt courant.

    La liste éliminatoire et l'implémentation de la barrière ne sont lues que pour une
    preuve qui en déclare (schéma 5).
    """
    hashes = evidence["artifact_hashes"]
    current = {
        "skill_sha256": sha256_file(skill_path),
        "cases_sha256": sha256_file(cases_path),
    }
    if "eliminatory_sha256" in hashes:
        current["eliminatory_sha256"] = sha256_file(eliminatory_path)
    stale: list[dict[str, Any]] = [
        {"artifact": name, "declared": hashes[name], "current": value}
        for name, value in current.items()
        if hashes[name] != value
    ]
    if evidence["cases"] != read_json(cases_path)["cases"]:
        stale.append({"artifact": "cases", "declared": "banque de cas de la preuve", "current": "banque de cas courante"})
    if "eliminatory_sha256" in hashes and evidence.get("eliminatory") != read_json(eliminatory_path):
        stale.append({"artifact": "eliminatory", "declared": "liste éliminatoire de la preuve",
                      "current": "liste éliminatoire courante"})
    declared_barrier = (evidence.get("manifest") or {}).get("barrier")
    if isinstance(declared_barrier, dict):
        current_gate = sha256_file(gate_path or GATE_PATH)
        if declared_barrier["implementation_sha256"] != current_gate:
            stale.append({"artifact": "gate_sha256", "declared": declared_barrier["implementation_sha256"],
                          "current": current_gate})
    return stale


def check_barrier_manifest(evidence: dict[str, Any], version: int) -> str | None:
    """Règle et empreinte de la barrière dans le manifeste ; message d'erreur ou None."""
    manifest = evidence.get("manifest")
    declared = manifest.get("barrier") if isinstance(manifest, dict) else None
    if version < 5:
        return None if declared is None else "règle de barrière inattendue avant le schéma 5"
    if (not isinstance(declared, dict) or set(declared) != {"rule", "implementation_sha256"}
            or not isinstance(declared["rule"], str) or not is_sha256(declared["implementation_sha256"])):
        return "règle de barrière absente ou invalide dans le manifeste"
    if declared["rule"] != gate.RULE:
        return f"règle de barrière de la preuve ({declared['rule']}) différente de la règle courante ({gate.RULE})"
    return None


def check_v4_fields(evidence: dict[str, Any], judges: list[str]) -> None:
    """Contrôles propres au schéma 4 : moteurs par juge, versions, modèles servis, items agentiques."""
    engine = evidence["models"]["engine"]
    manifest = evidence["manifest"]
    used = {engine, *(split_judge(judge)[0] for judge in judges)}
    versions = manifest.get("engine_versions")
    if (not isinstance(versions, dict) or set(versions) != used
            or any(not isinstance(value, str) or not value.strip() for value in versions.values())
            or manifest["baseline"].get("engine_version") != versions[engine]):
        raise ValueError("versions des moteurs absentes ou incohérentes dans le manifeste")
    commands = manifest.get("judge_command_sha256")
    if (not isinstance(commands, dict) or set(commands) != set(judges)
            or any(not isinstance(value, str) or len(value) != 64
                   or any(c not in "0123456789abcdef" for c in value) for value in commands.values())):
        raise ValueError("empreintes des commandes des juges absentes ou invalides dans le manifeste")
    served = evidence.get("served_models")
    if not isinstance(served, dict):
        raise ValueError("served_models absent de la preuve")
    if engine == "claude":
        respondent_provenance(served, evidence["models"]["respondent"])
    elif served.get("respondent") != []:
        raise ValueError("modèle servi du répondant inattendu pour un moteur sans provenance")
    judge_served = served.get("judges")
    if not isinstance(judge_served, dict) or set(judge_served) != set(judges):
        raise ValueError("modèles servis des juges absents ou différents des modèles demandés")
    for judge in judges:
        judge_engine, judge_model = split_judge(judge)
        if judge_engine == "claude":
            valid = served_matches(judge_model, judge_served[judge])
        else:
            valid = judge_served[judge] is None
        if not valid:
            raise ValueError(f"modèle servi du juge absent ou différent du modèle demandé : {judge}")
    agentic = evidence.get("agentic_items")
    if agentic is not None:
        case_ids = {case["id"] for case in evidence["cases"]}
        if (not isinstance(agentic, dict) or set(agentic) != case_ids
                or any(not isinstance(pair, dict) or set(pair) != {"baseline", "treatment"}
                       or any(count is not None and (type(count) is not int or count < 0)
                              for count in pair.values())
                       for pair in agentic.values())):
            raise ValueError("agentic_items invalide dans la preuve")


def verify_evidence(
    evidence: dict[str, Any],
    *,
    strict: bool = True,
    skill_path: Path = SKILL_PATH,
    cases_path: Path = CASES_PATH,
    eliminatory_path: Path = ELIMINATORY_PATH,
    gate_path: Path | None = None,
) -> dict[str, Any]:
    """Vérifie une preuve chargée, sans appel de modèle ni sortie console."""
    version = evidence_schema(evidence)
    hashes = evidence.get("artifact_hashes", {})
    required = ["skill_sha256", "cases_sha256"]
    if version >= 5:
        required += ["eliminatory_sha256", "eliminatory_json_sha256"]
    elif "eliminatory_sha256" in hashes or "eliminatory_json_sha256" in hashes:
        return {"ok": False, "error": "empreinte de liste éliminatoire inattendue avant le schéma 5"}
    if any(
        not isinstance(hashes.get(name), str)
        or len(hashes[name]) != 64
        or any(character not in "0123456789abcdef" for character in hashes[name])
        for name in required
    ):
        return {"ok": False, "error": "empreintes de preuve absentes ou invalides"}
    eliminatory = evidence.get("eliminatory") if version >= 5 else None
    if version >= 5 and hashes["eliminatory_json_sha256"] != json_digest(eliminatory):
        return {"ok": False, "error": "liste éliminatoire de la preuve altérée (eliminatory_json_sha256)"}
    barrier_error = check_barrier_manifest(evidence, version)
    if barrier_error:
        return {"ok": False, "error": barrier_error}
    declared_cases_digest = hashes.get("cases_json_sha256")
    if ((declared_cases_digest is None and (version >= 3 or (version == 2 and strict)))
            or (declared_cases_digest is not None and declared_cases_digest != json_digest(evidence.get("cases")))):
        return {"ok": False, "error": "banque de cas de la preuve altérée (cases_json_sha256)"}
    stale = stale_artifacts(evidence, skill_path, cases_path, eliminatory_path, gate_path)
    if stale and strict:
        return {"ok": False, "error": "artefacts de la preuve périmés par rapport au dépôt", "details": stale}
    cases = evidence["cases"]
    judges = evidence["models"]["judges"]
    validate_judges(judges, canonical=version >= 4)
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
    if version >= 4:
        check_v4_fields(evidence, judges)
    elif evidence["models"].get("engine") == "claude":
        served = evidence.get("served_models")
        respondent_provenance(served, evidence["models"]["respondent"])
        judge_served = served.get("judges")
        if (not isinstance(judge_served, dict) or set(judge_served) != set(judges)
                or any(not served_matches(j, judge_served[j]) for j in judges)):
            raise ValueError("modèles servis des juges absents ou différents des modèles demandés")
    summary = summarize(cases, evidence["blind_mappings"], judgments, eliminatory)
    if summary != evidence["summary"]:
        return {"ok": False, "error": "résumé incohérent"}
    report: dict[str, Any] = {"ok": True, **summary}
    if declared_cases_digest is None:
        report["cases_integrity"] = f"non contrôlable (preuve v{version})"
    if version < 3:
        report["judge_input_integrity"] = f"pas d’empreinte des entrées du juge (preuve v{version})"
    if stale:
        report["stale_artifacts"] = stale
    return report


def verify(
    path: Path,
    *,
    strict: bool = True,
    skill_path: Path = SKILL_PATH,
    cases_path: Path = CASES_PATH,
) -> int:
    report = verify_evidence(
        read_json(path / "evidence.json"), strict=strict, skill_path=skill_path, cases_path=cases_path
    )
    print(json.dumps(report, ensure_ascii=False))
    if not report["ok"]:
        return 1
    return 0 if campaign_passed(report) else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--engine", choices=ENGINES, default="codex")
    run_parser.add_argument("--respondent", default=None, help="Défaut selon le moteur.")
    run_parser.add_argument(
        "--judges", nargs="+", default=None,
        help="Juges `moteur:modèle` (ex. claude:claude-opus-5-5 codex:gpt-6-astra) ; un modèle seul "
        "utilise le moteur du répondant. Défaut selon le moteur.",
    )
    run_parser.add_argument("--campaign-id")
    run_parser.add_argument(
        "--reuse-baseline-from",
        type=Path,
        help="Réutiliser les témoins d'une preuve dont la banque de cas est identique.",
    )
    run_parser.add_argument(
        "--resume",
        action="store_true",
        help="Reprendre une campagne : réponses et verdicts déjà rendus sont relus.",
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
