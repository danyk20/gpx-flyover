# 00 — Agent protocol (every implementer agent reads this first)

## Roles

| Role | Who | Owns |
|---|---|---|
| Orchestrator | Main Claude Code session | Plan, contracts (`models.py`, `config.py`, `render/base.py`, `hud/base.py`), dependencies (`uv add`), dispatching, gates, integration fixes, `docs/plan/STATUS.md`, git commits (only with the user's OK) |
| Implementer | Claude Haiku 5.5, effort **medium**, one per work package | Only the files listed under "Files you own" in its WP spec |

## Dispatch (orchestrator)

Agent tool parameters for every WP:

```
subagent_type: "general-purpose"
model: "haiku"
effort: "medium"
description: "WP-07 clean+metrics"        # "WP-xx <3-4 words>"
prompt: <template below, filled in>
```

Send all WPs of a wave in **one message** so they run in parallel, wait for every report, then run the gate.

### Prompt template

```
You are a senior Python engineer implementing ONE work package of the "gpxflyover" project
(GPX track → 3D flyover MP4). Repository: /Users/danielkosc/Documents/Projects/gpx_visualisation

Work package: {WP_ID} — {WP_TITLE}

Read these files first, in this order, and nothing else unless your WP spec points you to it:
1. docs/plan/00-agent-protocol.md   (rules; mandatory)
2. docs/plan/wp/{WP_FILE}            (your specification)
3. the files listed under "Files you own" (they already contain stubs with the exact public signatures)
4. src/gpxflyover/models.py and src/gpxflyover/config.py (read-only shared contracts)

Implement the WP, write the tests it lists, run the commands under "Verify", fix until they pass,
then answer with the report format from the protocol.

Context from earlier gates:
{GATE_CONTEXT or "none"}
```

## Rules for implementer agents (mandatory)

1. **Scope.** Create or modify only the files under "Files you own". Everything else is read-only, in particular
   `models.py`, `config.py`, `render/base.py`, `hud/base.py`, `pyproject.toml`, `uv.lock`, `tests/contract_snapshot.json`,
   `docs/`, and other agents' modules.
2. **Contracts.** Keep every public name and signature exactly as stubbed (parameter names, order, defaults, return
   type). Add private helpers freely (`_name`). If a contract looks wrong or insufficient, do **not** change it: work
   around it locally if trivial, otherwise stop and report it under "Contract issues".
3. **uv only.** Run everything as `uv run --frozen <cmd>`. Never use `pip`, `python -m venv`, `uv add`, `uv remove`,
   `uv lock` or `uv sync --upgrade`. If a package is missing, stop and report it.
4. **Tests.** pytest, in the test files your WP names. Unit tests never touch the network: mark tests that need it
   `@pytest.mark.network`, tests that need a browser and token `@pytest.mark.cesium`, slow tests `@pytest.mark.slow`
   (all three are deselected by default). Use `tmp_path` and `tests/fixtures/`. Randomness only via
   `numpy.random.default_rng(seed)`.
5. **Run only your own tests while working:** `uv run --frozen pytest tests/test_<yours>.py -q`. Other agents edit
   other files at the same time; failures elsewhere are not yours. Mention them, don't fix them.
6. **Code quality.** Type hints on all public functions; docstrings state units (m, s, deg, m/s, px); vectorise with
   numpy where arrays are involved; library code logs with `logging.getLogger(__name__)` and never `print`s; no mutable
   global state except caches your WP explicitly allows; raise `ValueError` with a clear message for bad input.
7. **Lint.** `uv run --frozen ruff check <your files>` and `uv run --frozen ruff format <your files>` must be clean.
8. **Hands off.** No git commands. Never read, print or edit `.env` or tokens. Don't delete files you don't own.
   Never commit or upload the demo GPX anywhere.
9. **Time box.** If something still fails after about three serious attempts (for example a library behaves
   differently from the spec), stop, leave the best working state, and report exactly what you ran, the error, and
   what you tried.
10. **Honest tests.** Never weaken, skip or delete a test to make it pass. If an expected value in the spec looks
    wrong, say so in the report and explain why.

## Report format (the agent's final message)

```
WP: WP-xx
Status: DONE | PARTIAL | BLOCKED
Files changed: <list>
Tests: <final pytest summary line, e.g. "14 passed in 0.82s">
Lint: clean | <issues>
Deviations from spec: none | <list + reason>
Contract issues: none | <list>
Notes for integration: <what the orchestrator or later WPs must know>
```

## Gate checklist (orchestrator, after each wave)

1. `uv run --frozen pytest -q` (whole default suite) is green; `uv run --frozen ruff check .` is clean.
2. `uv run --frozen pytest tests/test_contracts.py -q` is green (no public signature changed).
3. Read each diff: scope respected, no stray files, no secrets, no skipped or weakened tests, units documented.
4. Run the wave-specific checks from PLAN.md §6 (manual `-m cesium` / `-m network` runs, looking at PNG/MP4 output).
5. Fix small issues directly. For larger ones dispatch a fresh Haiku agent with a focused prompt:
   "Fix-up for WP-xx: <failing test or symptom>, files: <list>, expected: <behaviour>".
6. Record the outcome in `docs/plan/STATUS.md`, including decisions later agents need (they go into the next
   prompts' "Context from earlier gates").
7. Update `CHANGELOG.md` (**[Unreleased]**) and the README status line, then commit the wave on its branch
   (`wave/<n>-<topic>`, Conventional Commits) and merge it into `main` (git approved by the user on 2026-12-21).

## Conventions shared by all WPs

* Units: metres, seconds, degrees, m/s internally. Conversion to km, min/km, mph, ft happens only in `hud/units.py`.
* Angles: heading 0° = north, clockwise, in `[0, 360)`; pitch negative = looking down.
* Coordinates: WGS84 degrees, `lat` before `lon` in Python signatures. JS receives `{lon, lat, h}` objects.
* Heights: GPX/HUD elevations are metres above mean sea level. Heights for 3D placement come only from
  `Renderer.sample_heights` (renderer height frame). Never mix the two.
* Times: timezone-aware UTC `datetime` everywhere; local time only for display (`hud/units.format_clock`).
* Arrays: `numpy.float64` unless stated; one value per track point (length N) or per video frame (length F).
* Frame files: `frames/{index:06d}.jpg` inside the run directory.
* Logging: `logging.getLogger(__name__)`; the CLI configures handlers (rich).
