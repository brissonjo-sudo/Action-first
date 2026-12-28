# Action First

Agent responses that start with the result or the next action.

## Install

Ask your agent:

```text
Install the Action First skill from https://github.com/brissonjo-sudo/action-first.
Review the files before installing and explain where it will be installed.
```

In Claude Code, install the plugin from this repository:

```text
/plugin marketplace add brissonjo-sudo/action-first
/plugin install action-first@action-first
```

Or copy `skills/action-first/` into your agent's skill directory. Invoke
`$action-first` in Codex. In Claude Code, invoke `/action-first` when the skill is copied
to `~/.claude/skills/`, or `/action-first:action-first` when installed as a plugin.

For a verifiable install, use a release archive and check it against `SHA256SUMS`
rather than the `main` branch. Installation does not
activate the mode by itself.

The mode stays active for the session until you say `stop action first` or
`mode normal`.

## Validation status

Action First's effectiveness is **not validated**. Automated judges mostly prefer the answers
written with the skill, but the skill evaluated in 0.1.3, unchanged in 0.1.4 and 0.1.5, fails the quality gate with a Claude respondent,
including one unfavourable safety verdict. No test with users has been run. Details (in French):
[cross-vendor campaigns](docs/audit/2026-12-07-cross-vendor.md) and
[variance measurement](docs/audit/2026-12-08-variance.md).

## What changes

**Before**

> Good question. There are several moving pieces in the authentication flow. You may
> want to inspect the function, then review the tests and possibly the dependencies.

**After**

> Open `src/auth.ts:42` and inspect the `verifyToken` call.
>
> 1. Fix the call.
> 2. Run `npm test -- auth.spec.ts`.
> 3. If it fails, capture the first error.

## Principles

- result or action first;
- numbered steps;
- a visible priority without truncating required content;
- progress and errors described concretely;
- no preamble, digression or empty closing.

Action First is an explicit output preference. It requires and infers no diagnosis.
It sends no data and installs no network service.

## Compatibility

The canonical format is Agent Skills. The repository also provides Claude and Codex
manifests. For Cursor, Copilot or another compatible agent, copy the skill folder into
the discovery path that tool expects.

## Verify

Ask the agent to use Action First and explain how to initialize an empty Git repository.
The response should lead with the command or first action, preserve every required step,
and omit generic closing filler.

## Provenance and limits

This project is distinct from
[`Skills-accessibilite`](https://github.com/brissonjo-sudo/Skills-accessibilite), which
remains the rigorous source for adaptations tied to explicitly declared needs. Action
First keeps general presentation principles and does not turn them into clinical claims.

MIT licensed. See [LICENSE](LICENSE).

Launch drafts and the measurement grid for D+7/D+30 are in [`docs/`](docs/).
