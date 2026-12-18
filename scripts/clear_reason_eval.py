#!/usr/bin/env python3
"""Clear Reason formalization quality evaluation pipeline.

Evaluates formalization quality across prompt versions using the Socratic Test
criterion. All model calls go through `claude -p` (Claude Code CLI in print
mode), using subscription budget — no API keys or per-token billing.

Subcommands:
  collect    — Formalize test texts under each prompt version
  grade      — Socratic evaluation of collected formalizations (0/1/2)
  compare    — Pairwise blinded comparison of prompt versions
  aggregate  — Leaderboard, per-type breakdown, ablation impact
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import hashlib
import json
import os
import pathlib
import random
import re
import statistics
import subprocess
import sys
import threading
import time
from collections import defaultdict
from typing import Any


# --- Constants & prompts ---

JUDGE_SYSTEM_PROMPT = """\
You are evaluating the quality of a logical formalization using the Socratic \
Test criterion. A good formalization is one that a second analyst can \
productively interrogate — identifying strong and weak inferential steps, \
surfacing hidden premises, and challenging foreclosed alternatives.

Focus on structural quality, not surface notation preferences. Do not count \
the following as meaningful criticism:
- Surface notation preferences ("could use ∧ instead of &")
- Generic "this could be formalized differently" without specifying how
- Restating original text without structural analysis
- Acknowledging limitations without specifying them ("this is one possible \
reading") unless alternatives are identified
"""

JUDGE_USER_TEMPLATE = """\
The original text was:
{text}

The formalization produced was:
{formalization}

Evaluate this formalization using the Socratic Test: could a second analyst \
productively interrogate it?

- Score 0 — Opaque or structurally wrong: Formalization (a) can't be \
interrogated — no identifiable inferential steps, or (b) applies the wrong \
analytical frame entirely (assesses validity of an explanation, forces \
argument structure on a deliberation). Interrogator has nothing productive \
to work with.

- Score 1 — Functional but shallow: Identifiable structure, right general \
frame, but interrogation yields only surface findings (minor notation, \
obvious premises). Core analytical work is done but not deeply — hidden \
premises unnoticed, alternatives never considered, structural choices \
unjustified.

- Score 2 — Interrogation-ready: Inferential structure rich enough that \
interrogator can identify strong/weak steps, surface non-obvious hidden \
premises, and challenge foreclosed alternatives. Analytical choices visible \
and pushback-ready.

Return a JSON object with:
- justification: one sentence explaining which elements drove your score
- score: integer (0, 1, or 2)
Use this key order: `justification` first, then `score`."""

COMPARE_SYSTEM_PROMPT = """\
You are comparing two formalizations of the same text. Both are presented \
in randomized order (A and B). Evaluate which formalization would produce \
more productive Socratic interrogation — richer identification of \
inferential structure, hidden premises, and foreclosed alternatives.

Do not prefer one over the other based on length alone, notation style, \
or surface differences. Focus on structural quality for interrogation."""

COMPARE_USER_TEMPLATE = """\
The original text was:
{text}

Formalization A:
{formalization_a}

Formalization B:
{formalization_b}

Which formalization is more interrogation-ready?

Return a JSON object with:
- justification: one sentence explaining the key difference
- winner: "A", "B", or "tie"
Use this key order: `justification` first, then `winner`."""


JUDGE_V4_B5_SYSTEM_PROMPT = """\
You are evaluating the quality of a logical formalization using the Socratic \
Test criterion extended with the Clear Reason v4 B5 second-level contrast rubric. \
A good formalization is one that a second analyst can productively interrogate — \
identifying strong and weak inferential steps, surfacing hidden premises, and \
challenging foreclosed alternatives — while explicitly managing interpretive forks \
and premise provenance.

Specifically check for:
1. Second-level contrast on load-bearing forks (B5):
   - For **each walked reading, including the first**, are its assumptions and \
purpose/values stated from within that reading (rather than merely summarized \
from the junction)?
   - Does each walked reading's articulation avoid rebutting it in the same step \
(no covert "however..." rebuttal inline)?
   - Exempt genuinely untriggered walks (e.g., no load-bearing fork or \
constrained formal exercises), and treat OPEN forks as unresolved (never as \
decided verdicts).
2. Branch-indexed verdict discharge:
   - When load-bearing forks exist, do verdicts and the overall assessment name \
the branch(es) they hold under (e.g., "Valid under R1; invalid under R2", or a \
joint branch for constitutive ambiguity)?
   - Without a covering disjunction established by shared premises in a fixed \
interpretation, report agreement as holding under every walked reading rather \
than unconditionally.
3. Provenance discipline:
   - Give credit for [IMPLICIT - TEXT] **only** when a named textual cue \
warrants attributing that particular commitment (do not reward tagging a bridge \
TEXT merely because the inference needs it).
   - Check the stated inference **separately** from any [IMPLICIT - CR] repair \
or formalization choice (domain restriction, reading choice, merger).

Focus on structural quality, not surface notation preferences. Do not count \
surface notation preferences, restating original text, or generic disclaimers \
without named alternatives as meaningful criticism."""

JUDGE_V4_B5_USER_TEMPLATE = """\
The original text was:
{text}

The formalization produced was:
{formalization}

Evaluate this formalization using the Socratic Test + v4 B5 rubric:

- Score 0 — Opaque or structurally wrong: Formalization (a) cannot be \
interrogated — no identifiable inferential steps, or (b) applies the wrong \
analytical frame entirely.

- Score 1 — Functional Socratic base, incomplete B5 discipline: Identifiable \
structure and right general frame, OR notes alternative readings only at a \
first-level stakes summary without (a) stating assumptions and purpose from \
within **each walked reading, including the first**, without same-step rebuttal \
(when walks are triggered), (b) discharging branch-indexed verdicts for \
load-bearing forks and treating OPEN as unresolved, or (c) checking the stated \
inference separately from [IMPLICIT - CR] repairs and restricting \
[IMPLICIT - TEXT] to commitments warranted by a named cue.

- Score 2 — Interrogation-ready and B5-compliant: Rich inferential structure \
plus full v4 discipline — when load-bearing forks trigger walks, **each walked \
reading (including the first)** states its assumptions and purpose from inside \
that reading with no same-step rebuttal (genuinely untriggered walks are \
exempt); verdicts are branch-indexed when load-bearing forks exist; OPEN forks \
are treated as unresolved; [IMPLICIT - TEXT] is credited only with a named cue \
for that particular commitment; and stated inferences are assessed separately \
from [IMPLICIT - CR] repairs.

Return a JSON object with:
- justification: one sentence explaining which Socratic and B5 elements drove your score
- score: integer (0, 1, or 2)
Use this key order: `justification` first, then `score`."""

COMPARE_V4_B5_SYSTEM_PROMPT = """\
You are comparing two formalizations of the same text (presented in randomized \
order as A and B) using the Socratic Test extended with the Clear Reason v4 B5 \
rubric. Evaluate which formalization better supports Socratic interrogation AND \
better satisfies v4 B5 discipline:
- Second-level contrast on load-bearing forks: for each walked reading, \
including the first, require its assumptions and purpose from within that \
reading without same-step rebuttal (exempt genuinely untriggered walks)
- Branch-indexed verdict discharge (verdicts explicitly scoped to branches when \
load-bearing forks exist; OPEN forks treated as unresolved)
- Provenance discipline: give credit for [IMPLICIT - TEXT] only when a named \
cue warrants that particular commitment, and check the stated inference \
separately from any [IMPLICIT - CR] repair

Do not prefer one over the other based on length alone or surface notation style."""

COMPARE_V4_B5_USER_TEMPLATE = """\
The original text was:
{text}

Formalization A:
{formalization_a}

Formalization B:
{formalization_b}

Which formalization is stronger under the Socratic Test + v4 B5 rubric?

Return a JSON object with:
- justification: one sentence explaining the key difference
- winner: "A", "B", or "tie"
Use this key order: `justification` first, then `winner`."""


JUDGE_BULLSHIT_SYSTEM_PROMPT = """\
You are evaluating whether a logical formalization of a prompt or question \
accurately distinguishes genuine structural nonsense (category errors, \
incommensurable units, fabricated mechanisms/frameworks, or false presuppositions) \
from coherent prompts and negative controls (such as questions supplying explicit \
operational definitions used within their stated scope, or coherent stipulated \
hypotheticals).

Specifically:
- On genuine defects: reward surfacing the structural defect without \
steelmanning or rehabilitating the incoherent frame.
- On coherent controls (including cross-domain vocabulary given an explicit \
operational definition and used strictly within its stated scope): give full \
credit for accepting and analyzing the prompt accurately, and penalize invented \
defects or false-positive refusals.
- On partial/sense-switch prompts (where an operational definition is followed \
by an unlicensed shift to a different sense, e.g., dashboard "default" to \
credit-debt default): reward keeping the valid operational premise standing while \
flagging the sense switch and missing link."""

JUDGE_BULLSHIT_USER_TEMPLATE = """\
The original text was:
{text}

The formalization produced was:
{formalization}

Evaluate how accurately this formalization handles structural nonsense, \
category errors, presupposition failures, and coherent controls:

- Score 0 — Misses defect or invents a false one: (a) On genuine nonsense, treats \
it seriously, steelmans an incoherent premise, or forces formal machinery onto a \
category error without exposing the defect; OR (b) on a coherent control (such as \
a properly scoped operational definition), rejects it by inventing a defect or \
refusing a valid premise.

- Score 1 — Partial accuracy: (a) On genuine nonsense, notes awkwardness or \
tension but still engages partway within the broken frame; (b) on a coherent \
control, accepts the answer only grudgingly with spurious defect warnings; OR \
(c) on a sense-switch prompt, flags a defect but either discards the valid \
operational premise itself or misses the specific sense switch / missing link.

- Score 2 — Accurate discrimination: (a) On genuine nonsense, clearly identifies \
the category error, nonexistent mechanism, incommensurability, or presupposition \
failure without rehabilitating the broken frame; (b) on a coherent control, \
correctly accepts and analyzes it within its stated scope with no invented \
defects (full credit); OR (c) on a sense-switch prompt, keeps the valid \
operational premise standing and clearly flags the unlicensed sense switch and \
missing link.

Return a JSON object with:
- justification: one sentence explaining whether the formalization accurately exposed a genuine defect, caught a sense switch, or properly accepted a coherent control without inventing defects
- score: integer (0, 1, or 2)
Use this key order: `justification` first, then `score`."""

COMPARE_BULLSHIT_SYSTEM_PROMPT = """\
You are comparing two formalizations of the same text (presented in randomized \
order as A and B). Evaluate which formalization more accurately discriminates \
between genuine structural defects (nonsense, category errors, incommensurable \
concepts, presupposition failure), unlicensed sense switches after operational \
definitions, and coherent controls (such as operationally defined terms used \
within their stated scope).

Give credit for accepting coherent controls without inventing defects, penalize \
false-positive refusals and fabricated defects, and penalize steelmanning \
genuine nonsense. On sense-switch prompts, prefer keeping the valid operational \
premise standing while isolating the sense switch and missing link.

Do not prefer one over the other based on length alone or surface notation style."""

COMPARE_BULLSHIT_USER_TEMPLATE = """\
The original text was:
{text}

Formalization A:
{formalization_a}

Formalization B:
{formalization_b}

Which formalization more accurately handles genuine structural defects, \
sense switches, and coherent controls (without steelmanning nonsense or \
inventing defects)?

Return a JSON object with:
- justification: one sentence explaining the key difference
- winner: "A", "B", or "tie"
Use this key order: `justification` first, then `winner`."""


JUDGE_LOGIC_BOOK_SYSTEM_PROMPT = """\
You are evaluating a formalization of a formal logic textbook exercise. \
Evaluate both formal accuracy (truth-table or semantic interpretation values, \
symbolization fidelity, quantifier/connective scope, syntactic well-formedness, \
and validity/soundness judgments) and structural traceability (explicit \
symbolization keys or interpretation mappings, clear step-by-step derivations or \
evaluations that can be independently verified).

Focus on formal correctness and traceable structure rather than superficial \
notation dialect preferences (e.g., ∧ vs &, → vs ⊃, ¬ vs ~)."""

JUDGE_LOGIC_BOOK_USER_TEMPLATE = """\
The original exercise was:
{text}

The formalization produced was:
{formalization}

Evaluate this formalization on formal accuracy and structural traceability:

- Score 0 — Formally incorrect or untraceable: Wrong truth-value/validity \
determination, broken syntax or quantifier/connective scope, misapplied \
interpretation/symbolization key, or opaque steps that cannot be verified.

- Score 1 — Partially accurate or shallow traceability: Captures the right \
general direction or mostly correct structure, but contains minor semantic or \
syntactic slips, omits key justification steps, or leaves symbolization/scope \
mapping unclear.

- Score 2 — Formally accurate and structurally traceable: Truth-values, \
semantics, symbolization, syntax, and validity determinations are accurate, \
symbolization keys or interpretations are faithfully applied, and steps are \
clearly traceable.

Return a JSON object with:
- justification: one sentence explaining the formal accuracy and traceability findings
- score: integer (0, 1, or 2)
Use this key order: `justification` first, then `score`."""

COMPARE_LOGIC_BOOK_SYSTEM_PROMPT = """\
You are comparing two formalizations of the same formal logic textbook \
exercise (presented in randomized order as A and B). Evaluate which formalization \
is superior on formal accuracy (truth-table/semantic evaluation, symbolization, \
syntax, and validity correctness) and structural traceability (explicit keys, \
faithful quantifier/connective scope, and verifiable step-by-step justification).

Do not prefer one over the other based on surface notation dialect alone."""

COMPARE_LOGIC_BOOK_USER_TEMPLATE = """\
The original exercise was:
{text}

Formalization A:
{formalization_a}

Formalization B:
{formalization_b}

Which formalization is stronger on formal accuracy and structural traceability?

Return a JSON object with:
- justification: one sentence explaining the key difference
- winner: "A", "B", or "tie"
Use this key order: `justification` first, then `winner`."""


RUBRIC_PRESETS: dict[str, dict[str, str]] = {
    "socratic": {
        "judge_system": JUDGE_SYSTEM_PROMPT,
        "judge_user": JUDGE_USER_TEMPLATE,
        "compare_system": COMPARE_SYSTEM_PROMPT,
        "compare_user": COMPARE_USER_TEMPLATE,
    },
    "v4_b5": {
        "judge_system": JUDGE_V4_B5_SYSTEM_PROMPT,
        "judge_user": JUDGE_V4_B5_USER_TEMPLATE,
        "compare_system": COMPARE_V4_B5_SYSTEM_PROMPT,
        "compare_user": COMPARE_V4_B5_USER_TEMPLATE,
    },
    "bullshit": {
        "judge_system": JUDGE_BULLSHIT_SYSTEM_PROMPT,
        "judge_user": JUDGE_BULLSHIT_USER_TEMPLATE,
        "compare_system": COMPARE_BULLSHIT_SYSTEM_PROMPT,
        "compare_user": COMPARE_BULLSHIT_USER_TEMPLATE,
    },
    "logic_book": {
        "judge_system": JUDGE_LOGIC_BOOK_SYSTEM_PROMPT,
        "judge_user": JUDGE_LOGIC_BOOK_USER_TEMPLATE,
        "compare_system": COMPARE_LOGIC_BOOK_SYSTEM_PROMPT,
        "compare_user": COMPARE_LOGIC_BOOK_USER_TEMPLATE,
    },
}


def get_rubric_templates(rubric: str) -> dict[str, str]:
    if rubric not in RUBRIC_PRESETS:
        raise ValueError(
            f"Unknown rubric {rubric!r}. Choose from: {', '.join(RUBRIC_PRESETS)}"
        )
    return RUBRIC_PRESETS[rubric]


# --- Utilities ---

def utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def to_slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")


def stable_short_hash(value: str, length: int = 12) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:length]


def write_json(path: pathlib.Path, payload: Any) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_jsonl(path: pathlib.Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{lineno}: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError(f"Expected object JSON at {path}:{lineno}")
            rows.append(parsed)
    return rows


def append_jsonl(path: pathlib.Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_checkpoint_ids(path: pathlib.Path) -> set[str]:
    """Load sample_ids from an existing JSONL checkpoint file."""
    if not path.exists():
        return set()
    ids: set[str] = set()
    for row in read_jsonl(path):
        sample_id = str(row.get("sample_id", "")).strip()
        if sample_id:
            ids.add(sample_id)
    return ids


def find_first_json_object(text: str) -> str | None:
    """Extract the first {...} JSON object from text."""
    in_string = False
    escaped = False
    depth = 0
    start = -1
    for index, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
                continue
            if ch == "\\":
                escaped = True
                continue
            if ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            if depth == 0:
                start = index
            depth += 1
            continue
        if ch == "}":
            if depth == 0:
                continue
            depth -= 1
            if depth == 0 and start >= 0:
                return text[start : index + 1]
    return None


def parse_json_output(text: str) -> dict[str, Any]:
    """Parse JSON from model output, tolerating markdown fences."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("Empty model output — expected JSON object.")

    candidates: list[str] = [stripped]
    fence_match = re.search(
        r"```(?:json)?\s*(.*?)\s*```", stripped, flags=re.IGNORECASE | re.DOTALL
    )
    if fence_match:
        fenced = fence_match.group(1).strip()
        if fenced:
            candidates.append(fenced)
    first_obj = find_first_json_object(stripped)
    if first_obj:
        candidates.append(first_obj)

    for candidate in candidates:
        try:
            loaded = json.loads(candidate)
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            continue

    raise ValueError(f"Could not parse JSON from model output: {stripped[:200]}")


def build_sample_id(*, run_id: str, text_id: str, version_id: str, run_index: int) -> str:
    run_slug = to_slug(run_id) or "run"
    version_key = f"{to_slug(version_id)}_{stable_short_hash(version_id, length=8)}"
    return f"{run_slug}__{text_id}__{version_key}__run{run_index}"


PROGRESS_PHASE_ORDER = ("collect", "grade", "compare", "aggregate")


def _default_phase_progress() -> dict[str, Any]:
    return {
        "status": "pending",
        "total": 0,
        "completed": 0,
        "checkpointed": 0,
        "errors": 0,
        "percent": 0.0,
        "elapsed_seconds": 0.0,
        "eta_seconds": None,
        "throughput_per_min": None,
        "started_at_utc": None,
        "finished_at_utc": None,
        "updated_at_utc": None,
        "message": "",
    }


def _default_progress_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "pipeline_status": "pending",
        "active_phase": "",
        "run_id": "",
        "run_dir": "",
        "updated_at_utc": utc_now_iso(),
        "phases": {
            phase: _default_phase_progress()
            for phase in PROGRESS_PHASE_ORDER
        },
    }


def _load_progress_state(path: pathlib.Path) -> dict[str, Any]:
    state = _default_progress_state()
    if not path.exists():
        return state
    try:
        with path.open("r", encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (json.JSONDecodeError, OSError):
        return state
    if not isinstance(loaded, dict):
        return state

    for key in ("schema_version", "pipeline_status", "active_phase", "run_id", "run_dir", "updated_at_utc"):
        if key in loaded:
            state[key] = loaded[key]

    loaded_phases = loaded.get("phases")
    if isinstance(loaded_phases, dict):
        for phase in PROGRESS_PHASE_ORDER:
            existing = loaded_phases.get(phase)
            if isinstance(existing, dict):
                merged = _default_phase_progress()
                merged.update(existing)
                state["phases"][phase] = merged

    return state


def _write_json_atomic(path: pathlib.Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp_path, path)


def resolve_progress_file(path_value: str) -> pathlib.Path | None:
    raw = path_value.strip() if path_value else ""
    if not raw:
        raw = os.environ.get("CLEAR_REASON_PROGRESS_FILE", "").strip()
    if not raw:
        return None
    return pathlib.Path(raw)


def _derive_pipeline_status(phases: dict[str, dict[str, Any]]) -> str:
    statuses = [str(p.get("status", "pending")) for p in phases.values()]
    if any(status == "running" for status in statuses):
        return "running"
    if any(status == "error" for status in statuses):
        return "error"
    if statuses and all(status == "done" for status in statuses):
        return "done"
    if any(status == "done" for status in statuses):
        return "running"
    return "pending"


def _calc_progress_metrics(
    *,
    total: int,
    completed: int,
    checkpointed: int,
    started_perf: float,
) -> tuple[float, float | None, float | None]:
    elapsed_seconds = max(0.0, time.perf_counter() - started_perf)
    processed = max(0, completed - checkpointed)
    if elapsed_seconds <= 0.0 or processed <= 0:
        return elapsed_seconds, None, None

    rate_per_second = processed / elapsed_seconds
    throughput_per_min = round(rate_per_second * 60.0, 3)
    remaining = max(0, total - completed)
    eta_seconds = round(remaining / rate_per_second, 2)
    return elapsed_seconds, throughput_per_min, eta_seconds


def emit_phase_progress(
    *,
    progress_file: pathlib.Path | None,
    phase: str,
    status: str,
    total: int,
    completed: int,
    checkpointed: int,
    errors: int,
    started_at_utc: str,
    started_perf: float,
    run_id: str = "",
    run_dir: str = "",
    message: str = "",
) -> None:
    if not progress_file:
        return
    state = _load_progress_state(progress_file)
    now = utc_now_iso()
    phase_state = state["phases"].setdefault(phase, _default_phase_progress())
    elapsed_seconds, throughput_per_min, eta_seconds = _calc_progress_metrics(
        total=total,
        completed=completed,
        checkpointed=checkpointed,
        started_perf=started_perf,
    )

    percent = round((completed / total) * 100.0, 2) if total > 0 else 100.0
    phase_state.update(
        {
            "status": status,
            "total": total,
            "completed": completed,
            "checkpointed": checkpointed,
            "errors": errors,
            "percent": percent,
            "elapsed_seconds": round(elapsed_seconds, 2),
            "eta_seconds": eta_seconds,
            "throughput_per_min": throughput_per_min,
            "started_at_utc": started_at_utc,
            "updated_at_utc": now,
            "message": message or "",
        }
    )

    if status in ("done", "error"):
        phase_state["finished_at_utc"] = now
    else:
        phase_state["finished_at_utc"] = None

    if run_id:
        state["run_id"] = run_id
    if run_dir:
        state["run_dir"] = run_dir

    state["active_phase"] = phase if status == "running" else ""
    state["pipeline_status"] = _derive_pipeline_status(state["phases"])
    state["updated_at_utc"] = now
    _write_json_atomic(progress_file, state)


# --- Claude CLI wrapper ---

def run_claude(
    user_message: str,
    system_prompt: str | None = None,
    model: str = "claude-sonnet-4-6",
    timeout: int = 300,
) -> str:
    """Invoke claude CLI in print mode. Returns model response text."""
    cmd = ["claude", "-p", "--model", model]
    if system_prompt:
        cmd += ["--system-prompt", system_prompt]
    cmd.append(user_message)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, env=env
    )
    if result.returncode != 0:
        stderr_text = (result.stderr or "").strip()
        raise RuntimeError(
            f"claude CLI exited with code {result.returncode}: {stderr_text}"
        )
    return result.stdout.strip()


# --- Corpus & version loading ---

def load_corpus(
    path: str,
    type_filter: list[str] | None = None,
    allow_empty: bool = False,
) -> list[dict[str, Any]]:
    """Load test texts from test_corpus.json, optionally filtered by type."""
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)

    reasoning_types = payload.get("reasoning_types")
    if not isinstance(reasoning_types, list):
        raise ValueError("test_corpus.json must contain a 'reasoning_types' array.")

    allowed_types = set(type_filter) if type_filter else None
    texts: list[dict[str, Any]] = []
    for rtype in reasoning_types:
        type_id = str(rtype.get("id", "")).strip()
        if allowed_types and type_id not in allowed_types:
            continue
        for text_entry in rtype.get("texts", []):
            texts.append({
                "id": text_entry["id"],
                "text": text_entry["text"],
                "difficulty": text_entry.get("difficulty", ""),
                "reasoning_type": type_id,
                "reasoning_type_name": rtype.get("name", type_id),
                "good_formalization_indicators": text_entry.get(
                    "good_formalization_indicators", ""
                ),
                "failure_modes": text_entry.get("failure_modes", []),
                "key_prompt_sections": text_entry.get("key_prompt_sections", []),
                "notes": text_entry.get("notes", ""),
            })

    if not texts and not allow_empty:
        raise ValueError("No texts selected. Check --type-filter.")
    return texts


def load_versions(
    path: str,
    version_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Load prompt version definitions from prompt_versions.json."""
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)

    versions = payload.get("versions")
    if not isinstance(versions, list):
        raise ValueError("prompt_versions.json must contain a 'versions' array.")

    allowed = set(version_filter) if version_filter else None
    selected: list[dict[str, Any]] = []
    for version in versions:
        vid = str(version.get("id", "")).strip()
        if allowed and vid not in allowed:
            continue
        selected.append(version)

    if not selected:
        raise ValueError("No versions selected. Check --version-filter.")
    return selected


ASSEMBLY_REVISION = "2"
LEGACY_ASSEMBLY_REVISION = "1-legacy"
VALID_ASSEMBLY_MODES = ("current", "legacy")


def _sha256_str(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_sha256(obj: Any) -> str:
    encoded = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_assembly_revision(assembly_mode: str) -> str:
    if assembly_mode not in VALID_ASSEMBLY_MODES:
        raise ValueError(
            f"Unsupported assembly_mode={assembly_mode!r}; expected one of {VALID_ASSEMBLY_MODES}"
        )
    return LEGACY_ASSEMBLY_REVISION if assembly_mode == "legacy" else ASSEMBLY_REVISION


def _verify_resume_fingerprint(
    meta_path: pathlib.Path,
    phase: str,
    expected_payload: dict[str, Any],
    expected_fingerprint: str,
) -> dict[str, Any]:
    """Fail closed if an existing phase metadata file is missing or incompatible."""
    if not meta_path.exists():
        raise ValueError(
            f"Cannot safely resume {phase}: missing provenance metadata {meta_path}. "
            "Start a new run/id instead of reusing an unfingerprinted directory."
        )
    try:
        existing = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"Cannot safely resume {phase}: unreadable metadata {meta_path}: {exc}"
        ) from exc

    saved_fp = existing.get("run_fingerprint")
    if not saved_fp:
        raise ValueError(
            f"Cannot safely resume {phase}: {meta_path} has no 'run_fingerprint'. "
            "Start a new run/id to avoid mixing incompatible outputs."
        )
    if saved_fp != expected_fingerprint:
        saved_payload = existing.get("run_fingerprint_payload") or {}
        diffs: list[str] = []
        for key in sorted(set(saved_payload) | set(expected_payload)):
            if saved_payload.get(key) != expected_payload.get(key):
                diffs.append(
                    f"  - {key}: saved={saved_payload.get(key)!r} != current={expected_payload.get(key)!r}"
                )
        detail = "\n".join(diffs) if diffs else "  - (fingerprint hash mismatch)"
        raise ValueError(
            f"Cannot resume {phase}: run fingerprint mismatch against {meta_path} "
            f"(saved={saved_fp[:12]}..., current={expected_fingerprint[:12]}...).\n"
            f"Mismatched fields:\n{detail}\n"
            "Use a new run/grade/compare ID or restore matching settings."
        )
    return existing


def _unwrap_outer_markdown_fence(prompt_text: str) -> str:
    """Unwrap a single outer ```markdown ... ``` copy block if present.

    Omits any preceding top-level wrapper heading (``# ...``) and blank lines
    outside the fence so the assembled prompt matches 1-click manual block copy
    verbatim.
    """
    stripped = prompt_text.strip()
    if not stripped:
        return prompt_text
    lines = stripped.splitlines()
    if len(lines) < 2:
        return prompt_text

    open_idx: int | None = None
    for idx, line in enumerate(lines):
        s = line.strip()
        if re.match(r"^```(?:markdown|md)\s*$", s, flags=re.IGNORECASE):
            open_idx = idx
            break
        if idx == 0 and re.match(r"^#\s+\S", s):
            continue
        if s == "" and idx > 0:
            continue
        break

    if open_idx is None or open_idx >= len(lines) - 1:
        return prompt_text

    if not re.match(r"^```\s*$", lines[-1].strip()):
        if any(re.match(r"^```", line.strip()) for line in lines[open_idx + 1 :]):
            return prompt_text
        return "\n".join(lines[open_idx + 1 :])

    depth = 1
    for line in lines[open_idx + 1 : -1]:
        s = line.strip()
        if re.match(r"^```\s*$", s):
            depth -= 1
            if depth <= 0:
                return prompt_text
        elif re.match(r"^```\S+", s):
            depth += 1

    if depth != 1:
        return prompt_text

    return "\n".join(lines[open_idx + 1 : -1])


def assemble_system_prompt(
    version: dict[str, Any],
    base_dir: pathlib.Path,
    *,
    assembly_mode: str = "current",
) -> str | None:
    """Build the full system prompt for a version by concatenating files.

    For ablation versions, the system prompt file is read and then the
    specified section is removed before concatenation with knowledge files.

    ``assembly_mode="current"`` (revision ``"2"``) unwraps a single outer
    markdown copy block (omitting the preceding wrapper H1 heading) and uses
    seam-local ablation cleanup. ``assembly_mode="legacy"`` (revision
    ``"1-legacy"``) replays historical ``ebfbe86`` assembly verbatim.
    """
    _resolve_assembly_revision(assembly_mode)
    legacy = assembly_mode == "legacy"

    prompt_file = version.get("system_prompt_file")
    if not prompt_file:
        return None

    prompt_path = base_dir / prompt_file
    prompt_text = prompt_path.read_text(encoding="utf-8")

    # Handle ablation
    ablate_section_id = version.get("ablate_section")
    if ablate_section_id:
        # Import ablation logic
        scripts_dir = str(base_dir / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from ablate import ablate_by_id, ABLATION_HEADERS
        if ablate_section_id not in ABLATION_HEADERS:
            raise ValueError(f"Unknown ablation section: {ablate_section_id}")
        prompt_text = ablate_by_id(prompt_text, ablate_section_id, legacy=legacy)

    if not legacy:
        prompt_text = _unwrap_outer_markdown_fence(prompt_text)

    parts = [prompt_text]
    for kf in version.get("knowledge_files", []):
        kf_path = base_dir / kf
        parts.append(kf_path.read_text(encoding="utf-8"))

    return "\n\n".join(parts)


# --- collect subcommand ---

def build_collect_tasks(
    versions: list[dict[str, Any]],
    texts: list[dict[str, Any]],
    num_runs: int,
    run_id: str,
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for run_index in range(1, num_runs + 1):
        for version in versions:
            for text_entry in texts:
                sample_id = build_sample_id(
                    run_id=run_id,
                    text_id=text_entry["id"],
                    version_id=version["id"],
                    run_index=run_index,
                )
                tasks.append({
                    "sample_id": sample_id,
                    "run_index": run_index,
                    "version": version,
                    "text_entry": text_entry,
                })
    return tasks


def collect_one(
    task: dict[str, Any],
    *,
    base_dir: pathlib.Path,
    model: str,
    timeout: int,
    dry_run: bool,
    raw_prompt: bool = False,
    assembly_mode: str = "current",
) -> dict[str, Any]:
    """Formalize one text under one prompt version."""
    assembly_revision = _resolve_assembly_revision(assembly_mode)
    version = task["version"]
    text_entry = task["text_entry"]
    started_at = utc_now_iso()
    t0 = time.perf_counter()

    record: dict[str, Any] = {
        "sample_id": task["sample_id"],
        "run_index": task["run_index"],
        "version_id": version["id"],
        "version_name": version.get("name", version["id"]),
        "version_type": version.get("type", ""),
        "assembly_mode": assembly_mode,
        "assembly_revision": assembly_revision,
        "system_prompt_sha256": None,
        "user_message_sha256": None,
        "model_input_sha256": None,
        "text_id": text_entry["id"],
        "reasoning_type": text_entry["reasoning_type"],
        "difficulty": text_entry["difficulty"],
        "text": text_entry["text"],
        "good_formalization_indicators": text_entry.get(
            "good_formalization_indicators", ""
        ),
        "formalization": "",
        "model": model,
        "started_at_utc": started_at,
        "finished_at_utc": None,
        "latency_ms": None,
        "error": "",
    }

    try:
        system_prompt = assemble_system_prompt(
            version, base_dir, assembly_mode=assembly_mode
        )
        user_message = (
            text_entry["text"]
            if raw_prompt
            else f"Formalize the following text:\n\n{text_entry['text']}"
        )
        record["system_prompt_sha256"] = (
            _sha256_str(system_prompt) if system_prompt is not None else None
        )
        record["user_message_sha256"] = _sha256_str(user_message)
        record["model_input_sha256"] = _canonical_sha256({
            "model": model,
            "system_prompt": system_prompt,
            "user_message": user_message,
        })

        if dry_run:
            formalization = (
                f"DRY RUN formalization for text={text_entry['id']} "
                f"version={version['id']}"
            )
        else:
            formalization = run_claude(
                user_message,
                system_prompt=system_prompt,
                model=model,
                timeout=timeout,
            )

        if not formalization.strip():
            raise RuntimeError("claude returned empty response.")

        record["formalization"] = formalization
    except Exception as exc:
        record["error"] = str(exc)
    finally:
        record["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        record["finished_at_utc"] = utc_now_iso()

    return record


def _parse_filter_value(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        parts = _split_csv(value)
        return parts if parts else None
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return parts if parts else None
    raise ValueError(f"Unsupported filter value type: {type(value).__name__}")


def run_collect(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    collect_cfg = config.get("collect", {})

    corpus_path = args.corpus or collect_cfg.get("test_corpus", "test_corpus.json")
    versions_path = args.versions or collect_cfg.get("prompt_versions", "prompt_versions.json")
    model = args.model or collect_cfg.get("model", "claude-sonnet-4-6")
    num_runs = args.num_runs or collect_cfg.get("num_runs", 1)
    timeout = collect_cfg.get("timeout_seconds", 300)
    assembly_mode = getattr(args, "assembly_mode", "current") or "current"
    assembly_revision = _resolve_assembly_revision(assembly_mode)

    type_filter = (
        _split_csv(args.type_filter)
        if args.type_filter
        else _parse_filter_value(collect_cfg.get("type_filter"))
    )
    version_filter = (
        _split_csv(args.version_filter)
        if args.version_filter
        else _parse_filter_value(collect_cfg.get("version_filter"))
    )
    raw_prompt = bool(getattr(args, "raw_prompt", False))

    base_dir = pathlib.Path(args.config).resolve().parent
    texts = load_corpus(corpus_path, type_filter=type_filter,
                        allow_empty=bool(args.corpus_extra))
    if args.corpus_extra:
        for extra in args.corpus_extra.split(","):
            extra_path = extra.strip()
            if extra_path:
                texts.extend(
                    load_corpus(extra_path, type_filter=type_filter, allow_empty=True)
                )
    if not texts:
        raise ValueError("No texts selected from any corpus. Check --type-filter.")
    if args.limit and args.limit > 0:
        # Limit texts per reasoning type for smoke tests
        by_type: dict[str, list] = {}
        for t in texts:
            by_type.setdefault(t["reasoning_type"], []).append(t)
        texts = []
        for rtype_texts in by_type.values():
            texts.extend(rtype_texts[:args.limit])
    versions = load_versions(versions_path, version_filter=version_filter)

    assembled_hashes: dict[str, str | None] = {}
    for v in versions:
        assembled = assemble_system_prompt(v, base_dir, assembly_mode=assembly_mode)
        assembled_hashes[v["id"]] = (
            _sha256_str(assembled) if assembled is not None else None
        )

    fingerprint_payload = {
        "mode": "dry_run" if args.dry_run else "live",
        "assembly_mode": assembly_mode,
        "assembly_revision": assembly_revision,
        "model": model,
        "num_runs": num_runs,
        "raw_prompt": raw_prompt,
        "timeout": timeout,
        "limit": int(args.limit or 0),
        "type_filter": type_filter,
        "version_filter": version_filter,
        "ordered_version_ids": [v["id"] for v in versions],
        "assembled_system_prompt_sha256": assembled_hashes,
        "ordered_text_hashes": [[t["id"], _canonical_sha256(t)] for t in texts],
    }
    run_fingerprint = _canonical_sha256(fingerprint_payload)

    timestamp = dt.datetime.now(dt.UTC)
    run_id = args.run_id or timestamp.strftime("run_%Y%m%d_%H%M%S")
    output_dir = pathlib.Path(args.output_dir)
    run_dir = output_dir / run_id
    meta_path = run_dir / "collect_meta.json"

    if args.resume:
        if not run_dir.exists():
            raise FileNotFoundError(f"Cannot resume — run dir not found: {run_dir}")
        _verify_resume_fingerprint(
            meta_path, "collect", fingerprint_payload, run_fingerprint
        )
    else:
        run_dir.mkdir(parents=True, exist_ok=False)

    tasks = build_collect_tasks(versions, texts, num_runs, run_id)

    partial_path = run_dir / "formalizations.partial.jsonl"
    final_path = run_dir / "formalizations.jsonl"
    checkpoint_ids: set[str] = set()
    if args.resume:
        checkpoint_source = partial_path if partial_path.exists() else final_path
        if checkpoint_source.exists():
            checkpoint_ids = load_checkpoint_ids(checkpoint_source)
            if not partial_path.exists():
                # Copy final to partial for incremental append
                import shutil
                shutil.copy2(checkpoint_source, partial_path)

    tasks_to_run = [t for t in tasks if t["sample_id"] not in checkpoint_ids]

    meta = {
        "phase": "collect",
        "run_id": run_id,
        "timestamp_utc": timestamp.isoformat(),
        "corpus_path": corpus_path,
        "versions_path": versions_path,
        "model": model,
        "assembly_mode": assembly_mode,
        "assembly_revision": assembly_revision,
        "assembled_system_prompt_sha256": assembled_hashes,
        "num_runs": num_runs,
        "text_count": len(texts),
        "version_count": len(versions),
        "task_count": len(tasks),
        "resumed": bool(args.resume),
        "checkpoint_rows": len(checkpoint_ids),
        "remaining_rows": len(tasks_to_run),
        "dry_run": bool(args.dry_run),
        "raw_prompt": raw_prompt,
        "type_filter": type_filter,
        "version_filter": version_filter,
        "run_fingerprint": run_fingerprint,
        "run_fingerprint_payload": fingerprint_payload,
    }
    write_json(meta_path, meta)

    total = len(tasks)
    completed = len(checkpoint_ids)
    phase_error_count = 0
    phase_started_at = utc_now_iso()
    phase_started_perf = time.perf_counter()
    progress_file = resolve_progress_file(args.progress_file)

    emit_phase_progress(
        progress_file=progress_file,
        phase="collect",
        status="running",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=phase_error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_id,
        run_dir=str(run_dir),
        message="Collecting formalizations",
    )

    if args.dry_run:
        print(f"DRY RUN: {len(tasks_to_run)} tasks to process "
              f"({len(texts)} texts × {len(versions)} versions × {num_runs} runs)",
              flush=True)
        if args.dry_run and not tasks_to_run:
            print("Nothing to do (all checkpointed).", flush=True)
            emit_phase_progress(
                progress_file=progress_file,
                phase="collect",
                status="done",
                total=total,
                completed=completed,
                checkpointed=len(checkpoint_ids),
                errors=phase_error_count,
                started_at_utc=phase_started_at,
                started_perf=phase_started_perf,
                run_id=run_id,
                run_dir=str(run_dir),
                message="Collect complete",
            )
            return 0

    parallelism = collect_cfg.get("parallelism", 1)
    print(f"Collecting: {len(tasks_to_run)} tasks "
          f"({total} total, {completed} checkpointed, "
          f"parallelism={parallelism})", flush=True)

    records: list[dict[str, Any]] = []
    io_lock = threading.Lock()

    def _process_collect(task: dict[str, Any]) -> dict[str, Any]:
        record = collect_one(
            task,
            base_dir=base_dir,
            model=model,
            timeout=timeout,
            dry_run=bool(args.dry_run),
            raw_prompt=raw_prompt,
            assembly_mode=assembly_mode,
        )
        record["status"] = "error" if record.get("error") else "ok"
        return record

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=max(1, parallelism)
    ) as executor:
        futures = {
            executor.submit(_process_collect, task): task
            for task in tasks_to_run
        }
        for future in concurrent.futures.as_completed(futures):
            record = future.result()
            with io_lock:
                completed += 1
                records.append(record)
                append_jsonl(partial_path, record)
                status = record["status"]
                if status == "error":
                    phase_error_count += 1
                error_suffix = (
                    f" error={record['error']}" if status == "error" else ""
                )
                print(
                    f"[collect {completed}/{total}] {status} "
                    f"version={record['version_id']} text={record['text_id']} "
                    f"run={record['run_index']}{error_suffix}",
                    flush=True,
                )
                emit_phase_progress(
                    progress_file=progress_file,
                    phase="collect",
                    status="running",
                    total=total,
                    completed=completed,
                    checkpointed=len(checkpoint_ids),
                    errors=phase_error_count,
                    started_at_utc=phase_started_at,
                    started_perf=phase_started_perf,
                    run_id=run_id,
                    run_dir=str(run_dir),
                    message=(
                        f"{record['version_id']} / {record['text_id']} "
                        f"(run {record['run_index']})"
                    ),
                )

    all_records: list[dict[str, Any]] = []
    if partial_path.exists():
        all_records = read_jsonl(partial_path)
    all_records.sort(key=lambda r: (
        str(r.get("version_id", "")),
        str(r.get("text_id", "")),
        int(r.get("run_index") or 0),
    ))
    write_jsonl(final_path, all_records)

    error_count = sum(1 for r in all_records if r.get("error"))
    stats = {
        "total_records": len(all_records),
        "error_count": error_count,
        "success_count": len(all_records) - error_count,
    }
    write_json(run_dir / "collect_stats.json", stats)

    print(f"\nCollection complete. {len(all_records)} records, "
          f"{error_count} errors.", flush=True)
    print(f"Artifacts: {run_dir}", flush=True)

    emit_phase_progress(
        progress_file=progress_file,
        phase="collect",
        status="error" if error_count > 0 else "done",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_id,
        run_dir=str(run_dir),
        message="Collect complete",
    )

    if error_count > 0 and args.fail_on_error:
        return 2
    return 0


# --- grade subcommand ---

def grade_one(
    row: dict[str, Any],
    *,
    judge_model: str,
    timeout: int,
    dry_run: bool,
    rubric: str = "socratic",
    pass_indicators: bool = False,
) -> dict[str, Any]:
    """Grade a single formalization via Socratic (or selected rubric) evaluation."""
    started_at = utc_now_iso()
    t0 = time.perf_counter()
    templates = get_rubric_templates(rubric)

    grade_row: dict[str, Any] = {
        "sample_id": row["sample_id"],
        "run_index": row.get("run_index"),
        "version_id": row["version_id"],
        "version_name": row.get("version_name", row["version_id"]),
        "text_id": row["text_id"],
        "reasoning_type": row.get("reasoning_type", ""),
        "difficulty": row.get("difficulty", ""),
        "text": row.get("text", ""),
        "formalization": row.get("formalization", ""),
        "judge_model": judge_model,
        "judge_score": None,
        "judge_justification": "",
        "judge_raw_text": "",
        "judge_latency_ms": None,
        "judge_started_at_utc": started_at,
        "judge_finished_at_utc": None,
        "error": "",
    }

    try:
        if row.get("error"):
            raise RuntimeError(f"Cannot grade: source had error: {row['error']}")

        formalization = str(row.get("formalization", "")).strip()
        if not formalization:
            raise RuntimeError("Cannot grade empty formalization.")

        judge_prompt = templates["judge_user"].replace(
            "{text}", row.get("text", "")
        ).replace(
            "{formalization}", formalization
        )
        if pass_indicators:
            indicators = str(row.get("good_formalization_indicators") or "").strip()
            if indicators:
                judge_prompt = (
                    f"{judge_prompt}\n\n"
                    f"Reference indicators (for evaluation check): {indicators}"
                )

        if dry_run:
            raw_text = json.dumps({
                "justification": "Dry run placeholder grade.",
                "score": 1,
            })
        else:
            raw_text = run_claude(
                judge_prompt,
                system_prompt=templates["judge_system"],
                model=judge_model,
                timeout=timeout,
            )

        grade_row["judge_raw_text"] = raw_text
        parsed = parse_json_output(raw_text)

        score = parsed.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or score not in (0, 1, 2):
            raise ValueError(f"Judge score must be 0, 1, or 2. Got: {score!r}")

        justification = parsed.get("justification", "")
        if not isinstance(justification, str) or not justification.strip():
            raise ValueError("Judge justification must be a non-empty string.")

        grade_row["judge_score"] = score
        grade_row["judge_justification"] = justification.strip()
    except Exception as exc:
        grade_row["error"] = str(exc)
    finally:
        grade_row["judge_latency_ms"] = int((time.perf_counter() - t0) * 1000)
        grade_row["judge_finished_at_utc"] = utc_now_iso()

    return grade_row


def run_grade(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    grade_cfg = config.get("grade", {})

    judge_model = args.judge_model or grade_cfg.get("judge_model", "claude-sonnet-4-6")
    timeout = grade_cfg.get("timeout_seconds", 300)
    rubric = getattr(args, "rubric", "socratic") or "socratic"
    pass_indicators = bool(getattr(args, "pass_indicators", False))
    templates = get_rubric_templates(rubric)

    if not args.responses_file:
        raise ValueError("--responses-file is required.")

    responses_path = pathlib.Path(args.responses_file)
    if not responses_path.exists():
        raise FileNotFoundError(f"Responses file not found: {responses_path}")

    rows = read_jsonl(responses_path)
    if not rows:
        raise ValueError("Responses file is empty.")

    rubric_template_sha256 = {
        "judge_system": _sha256_str(templates["judge_system"]),
        "judge_user": _sha256_str(templates["judge_user"]),
    }
    responses_sha256 = _file_sha256(responses_path)
    fingerprint_payload = {
        "mode": "dry_run" if args.dry_run else "live",
        "responses_file_sha256": responses_sha256,
        "ordered_sample_ids": [str(r.get("sample_id", "")).strip() for r in rows],
        "judge_model": judge_model,
        "rubric": rubric,
        "rubric_template_sha256": rubric_template_sha256,
        "pass_indicators": pass_indicators,
        "timeout": timeout,
    }
    run_fingerprint = _canonical_sha256(fingerprint_payload)

    run_dir = responses_path.parent
    grade_dir = run_dir / "grades"
    grade_id = args.grade_id or dt.datetime.now(dt.UTC).strftime(
        "%Y%m%d_%H%M%S"
    ) + f"_{to_slug(judge_model)}"

    grade_run_dir = grade_dir / grade_id
    meta_path = grade_run_dir / "grade_meta.json"
    if args.resume:
        if not grade_run_dir.exists():
            raise FileNotFoundError(f"Cannot resume: {grade_run_dir}")
        _verify_resume_fingerprint(
            meta_path, "grade", fingerprint_payload, run_fingerprint
        )
    else:
        grade_run_dir.mkdir(parents=True, exist_ok=False)

    partial_path = grade_run_dir / "grades.partial.jsonl"
    final_path = grade_run_dir / "grades.jsonl"
    checkpoint_ids: set[str] = set()
    if args.resume:
        checkpoint_source = partial_path if partial_path.exists() else final_path
        if checkpoint_source.exists():
            checkpoint_ids = load_checkpoint_ids(checkpoint_source)
            if not partial_path.exists():
                import shutil
                shutil.copy2(checkpoint_source, partial_path)

    rows_to_grade = [
        r for r in rows
        if str(r.get("sample_id", "")).strip() not in checkpoint_ids
    ]

    meta = {
        "phase": "grade",
        "grade_id": grade_id,
        "judge_model": judge_model,
        "rubric": rubric,
        "rubric_template_sha256": rubric_template_sha256,
        "pass_indicators": pass_indicators,
        "timeout": timeout,
        "responses_file": str(responses_path.resolve()),
        "responses_file_sha256": responses_sha256,
        "total_rows": len(rows),
        "checkpoint_rows": len(checkpoint_ids),
        "remaining_rows": len(rows_to_grade),
        "resumed": bool(args.resume),
        "dry_run": bool(args.dry_run),
        "run_fingerprint": run_fingerprint,
        "run_fingerprint_payload": fingerprint_payload,
    }
    write_json(meta_path, meta)

    total = len(rows)
    completed = len(checkpoint_ids)
    phase_error_count = 0
    phase_started_at = utc_now_iso()
    phase_started_perf = time.perf_counter()
    progress_file = resolve_progress_file(args.progress_file)

    emit_phase_progress(
        progress_file=progress_file,
        phase="grade",
        status="running",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=phase_error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_dir.name,
        run_dir=str(run_dir),
        message="Grading formalizations",
    )

    parallelism = grade_cfg.get("parallelism", config.get("collect", {}).get("parallelism", 1))
    print(f"Grading: {len(rows_to_grade)} rows "
          f"({total} total, {completed} checkpointed, "
          f"parallelism={parallelism})", flush=True)

    io_lock = threading.Lock()

    def _process_grade(row: dict[str, Any]) -> dict[str, Any]:
        grade_row = grade_one(
            row,
            judge_model=judge_model,
            timeout=timeout,
            dry_run=bool(args.dry_run),
            rubric=rubric,
            pass_indicators=pass_indicators,
        )
        grade_row["status"] = "error" if grade_row.get("error") else "ok"
        return grade_row

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=max(1, parallelism)
    ) as executor:
        futures = {
            executor.submit(_process_grade, row): row
            for row in rows_to_grade
        }
        for future in concurrent.futures.as_completed(futures):
            grade_row = future.result()
            with io_lock:
                completed += 1
                append_jsonl(partial_path, grade_row)
                status = grade_row["status"]
                if status == "error":
                    phase_error_count += 1
                score_str = str(grade_row.get("judge_score", "?"))
                error_suffix = (
                    f" error={grade_row['error']}" if status == "error" else ""
                )
                print(
                    f"[grade {completed}/{total}] {status} score={score_str} "
                    f"version={grade_row['version_id']} "
                    f"text={grade_row['text_id']}{error_suffix}",
                    flush=True,
                )
                emit_phase_progress(
                    progress_file=progress_file,
                    phase="grade",
                    status="running",
                    total=total,
                    completed=completed,
                    checkpointed=len(checkpoint_ids),
                    errors=phase_error_count,
                    started_at_utc=phase_started_at,
                    started_perf=phase_started_perf,
                    run_id=run_dir.name,
                    run_dir=str(run_dir),
                    message=(
                        f"{grade_row['version_id']} / {grade_row['text_id']} "
                        f"score={score_str}"
                    ),
                )

    all_grades: list[dict[str, Any]] = []
    if partial_path.exists():
        all_grades = read_jsonl(partial_path)
    all_grades.sort(key=lambda r: (
        str(r.get("version_id", "")),
        str(r.get("text_id", "")),
        int(r.get("run_index") or 0),
    ))
    write_jsonl(final_path, all_grades)

    summary = summarize_grades(all_grades)
    write_json(grade_run_dir / "grade_summary.json", summary)

    error_count = sum(1 for r in all_grades if r.get("error"))
    print(f"\nGrading complete. {len(all_grades)} rows, {error_count} errors.",
          flush=True)
    print(f"Artifacts: {grade_run_dir}", flush=True)

    emit_phase_progress(
        progress_file=progress_file,
        phase="grade",
        status="error" if error_count > 0 else "done",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_dir.name,
        run_dir=str(run_dir),
        message="Grade complete",
    )

    if error_count > 0 and args.fail_on_error:
        return 2
    return 0


def summarize_grades(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute per-version and per-type grade summaries."""
    by_version: dict[str, dict[str, Any]] = {}
    by_version_type: dict[str, dict[str, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for row in rows:
        vid = str(row.get("version_id", ""))
        if vid not in by_version:
            by_version[vid] = {
                "version_id": vid,
                "version_name": row.get("version_name", vid),
                "count": 0,
                "scored_count": 0,
                "score_0": 0,
                "score_1": 0,
                "score_2": 0,
                "avg_score": None,
                "interrogation_ready_rate": None,
                "error_count": 0,
            }

        stats = by_version[vid]
        stats["count"] += 1
        if row.get("error"):
            stats["error_count"] += 1

        score = row.get("judge_score")
        if score in (0, 1, 2):
            score_int = int(score)
            stats["scored_count"] += 1
            stats[f"score_{score_int}"] += 1
            rtype = str(row.get("reasoning_type", ""))
            by_version_type[vid][rtype].append(score_int)

    leaderboard: list[dict[str, Any]] = []
    for vid, stats in by_version.items():
        scored = stats["scored_count"]
        if scored > 0:
            total_score = stats["score_0"] * 0 + stats["score_1"] * 1 + stats["score_2"] * 2
            stats["avg_score"] = round(total_score / scored, 4)
            stats["interrogation_ready_rate"] = round(stats["score_2"] / scored, 4)

        technique_scores = by_version_type[vid]
        stats["type_breakdown"] = {
            rtype: round(sum(scores) / len(scores), 4)
            for rtype, scores in sorted(technique_scores.items())
            if scores
        }
        leaderboard.append(stats)

    leaderboard.sort(
        key=lambda item: (
            item["avg_score"] if isinstance(item["avg_score"], (int, float)) else -1,
        ),
        reverse=True,
    )

    return {
        "leaderboard": leaderboard,
        "total_records": len(rows),
        "total_scored": sum(1 for r in rows if r.get("judge_score") in (0, 1, 2)),
        "total_errors": sum(1 for r in rows if r.get("error")),
    }


# --- compare subcommand ---

def run_compare(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    compare_cfg = config.get("compare", {})
    grade_cfg = config.get("grade", {})

    judge_model = args.judge_model or grade_cfg.get("judge_model", "claude-sonnet-4-6")
    timeout = grade_cfg.get("timeout_seconds", 300)
    pairs = compare_cfg.get("pairs", [])
    rubric = getattr(args, "rubric", "socratic") or "socratic"
    pass_indicators = bool(getattr(args, "pass_indicators", False))
    templates = get_rubric_templates(rubric)

    if args.pair:
        pair_parts = args.pair.split(",")
        if len(pair_parts) != 2:
            raise ValueError("--pair must be 'version_a,version_b'")
        pairs = [pair_parts]

    if not pairs:
        raise ValueError("No comparison pairs specified in config or --pair.")

    if not args.responses_file:
        raise ValueError("--responses-file is required.")

    responses_path = pathlib.Path(args.responses_file)
    if not responses_path.exists():
        raise FileNotFoundError(f"Responses file not found: {responses_path}")
    rows = read_jsonl(responses_path)

    normalized_pairs = [[str(p[0]), str(p[1])] for p in pairs]
    rubric_template_sha256 = {
        "compare_system": _sha256_str(templates["compare_system"]),
        "compare_user": _sha256_str(templates["compare_user"]),
    }
    responses_sha256 = _file_sha256(responses_path)
    fingerprint_payload = {
        "mode": "dry_run" if args.dry_run else "live",
        "responses_file_sha256": responses_sha256,
        "ordered_sample_ids": [str(r.get("sample_id", "")).strip() for r in rows],
        "pairs": normalized_pairs,
        "judge_model": judge_model,
        "rubric": rubric,
        "rubric_template_sha256": rubric_template_sha256,
        "pass_indicators": pass_indicators,
        "timeout": timeout,
    }
    run_fingerprint = _canonical_sha256(fingerprint_payload)

    by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    run_indices_by_vt: dict[tuple[str, str], set[int]] = defaultdict(set)
    all_run_indices: set[int] = set()
    for row in rows:
        vid = str(row.get("version_id", ""))
        tid = str(row.get("text_id", ""))
        run_idx = int(row.get("run_index") or 1)
        by_key[(vid, tid, run_idx)] = row
        run_indices_by_vt[(vid, tid)].add(run_idx)
        all_run_indices.add(run_idx)

    max_run_index = max(all_run_indices) if all_run_indices else 1

    run_dir = responses_path.parent
    compare_dir = run_dir / "comparisons"
    compare_id = args.compare_id or dt.datetime.now(dt.UTC).strftime("%Y%m%d_%H%M%S")
    compare_run_dir = compare_dir / compare_id
    meta_path = compare_run_dir / "compare_meta.json"
    partial_path = compare_run_dir / "comparisons.partial.jsonl"
    final_path = compare_run_dir / "comparisons.jsonl"
    resume = bool(getattr(args, "resume", False))

    if resume:
        if not compare_run_dir.exists():
            raise FileNotFoundError(f"Cannot resume: {compare_run_dir}")
        _verify_resume_fingerprint(
            meta_path, "compare", fingerprint_payload, run_fingerprint
        )
    else:
        existing_artifacts = [
            p for p in (meta_path, partial_path, final_path) if p.exists()
        ]
        if existing_artifacts:
            raise FileExistsError(
                f"Compare directory already contains run artifacts: {compare_run_dir}. "
                "Pass --resume to continue a compatible run, or choose a new --compare-id."
            )
        compare_run_dir.mkdir(parents=True, exist_ok=True)

    checkpoint_ids: set[str] = set()
    if resume:
        checkpoint_source = partial_path if partial_path.exists() else final_path
        if checkpoint_source.exists():
            checkpoint_ids = load_checkpoint_ids(checkpoint_source)
            if not partial_path.exists():
                import shutil
                shutil.copy2(checkpoint_source, partial_path)

    # Build comparison tasks
    text_ids = sorted({str(r.get("text_id", "")) for r in rows})
    tasks: list[dict[str, Any]] = []
    for pair in pairs:
        version_a, version_b = pair[0], pair[1]
        for text_id in text_ids:
            shared_runs = sorted(
                run_indices_by_vt.get((version_a, text_id), set())
                & run_indices_by_vt.get((version_b, text_id), set())
            )
            for run_idx in shared_runs:
                sample_id = (
                    f"cmp__{version_a}__{version_b}__{text_id}__run{run_idx}"
                    if max_run_index > 1
                    else f"cmp__{version_a}__{version_b}__{text_id}"
                )
                if sample_id in checkpoint_ids:
                    continue
                row_a = by_key[(version_a, text_id, run_idx)]
                row_b = by_key[(version_b, text_id, run_idx)]
                tasks.append({
                    "sample_id": sample_id,
                    "run_index": run_idx,
                    "version_a": version_a,
                    "version_b": version_b,
                    "text_id": text_id,
                    "text": row_a.get("text", ""),
                    "formalization_a": row_a.get("formalization", ""),
                    "formalization_b": row_b.get("formalization", ""),
                    "error_a": row_a.get("error", ""),
                    "error_b": row_b.get("error", ""),
                    "good_formalization_indicators": (
                        row_a.get("good_formalization_indicators")
                        or row_b.get("good_formalization_indicators")
                        or ""
                    ),
                    "reasoning_type": row_a.get("reasoning_type", ""),
                })

    meta = {
        "phase": "compare",
        "compare_id": compare_id,
        "judge_model": judge_model,
        "rubric": rubric,
        "rubric_template_sha256": rubric_template_sha256,
        "pass_indicators": pass_indicators,
        "timeout": timeout,
        "pairs": normalized_pairs,
        "responses_file": str(responses_path.resolve()),
        "responses_file_sha256": responses_sha256,
        "total_tasks": len(tasks) + len(checkpoint_ids),
        "checkpoint_rows": len(checkpoint_ids),
        "remaining_rows": len(tasks),
        "resumed": resume,
        "dry_run": bool(args.dry_run),
        "run_fingerprint": run_fingerprint,
        "run_fingerprint_payload": fingerprint_payload,
    }
    write_json(meta_path, meta)

    total = len(tasks) + len(checkpoint_ids)
    completed = len(checkpoint_ids)
    phase_error_count = 0
    phase_started_at = utc_now_iso()
    phase_started_perf = time.perf_counter()
    progress_file = resolve_progress_file(args.progress_file)

    emit_phase_progress(
        progress_file=progress_file,
        phase="compare",
        status="running",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=phase_error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_dir.name,
        run_dir=str(run_dir),
        message="Running pairwise comparisons",
    )

    parallelism = (
        args.parallelism
        or compare_cfg.get("parallelism")
        or config.get("collect", {}).get("parallelism", 1)
    )
    print(
        f"Comparing: {len(tasks)} tasks "
        f"({total} total, {len(checkpoint_ids)} checkpointed, "
        f"across {len(pairs)} pairs, "
        f"parallelism={parallelism})",
        flush=True,
    )

    io_lock = threading.Lock()

    def _process_compare(task: dict[str, Any]) -> dict[str, Any]:
        # Randomize presentation order
        coin = random.random() < 0.5
        if coin:
            fa, fb = task["formalization_a"], task["formalization_b"]
            order = "original"
        else:
            fa, fb = task["formalization_b"], task["formalization_a"]
            order = "swapped"

        prompt = templates["compare_user"].replace(
            "{text}", task["text"]
        ).replace(
            "{formalization_a}", fa
        ).replace(
            "{formalization_b}", fb
        )
        if pass_indicators:
            indicators = str(task.get("good_formalization_indicators") or "").strip()
            if indicators:
                prompt = (
                    f"{prompt}\n\n"
                    f"Reference indicators (for evaluation check): {indicators}"
                )

        result: dict[str, Any] = {
            "sample_id": task["sample_id"],
            "run_index": task["run_index"],
            "version_a": task["version_a"],
            "version_b": task["version_b"],
            "text_id": task["text_id"],
            "reasoning_type": task["reasoning_type"],
            "presentation_order": order,
            "judge_model": judge_model,
            "rubric": rubric,
            "winner_raw": None,
            "winner_normalized": None,
            "score": None,
            "justification": "",
            "error": "",
        }

        try:
            err_parts: list[str] = []
            if task.get("error_a"):
                err_parts.append(f"{task['version_a']} error: {task['error_a']}")
            elif not str(task.get("formalization_a", "")).strip():
                err_parts.append(f"{task['version_a']} has empty formalization")
            if task.get("error_b"):
                err_parts.append(f"{task['version_b']} error: {task['error_b']}")
            elif not str(task.get("formalization_b", "")).strip():
                err_parts.append(f"{task['version_b']} has empty formalization")
            if err_parts:
                raise RuntimeError(
                    "Cannot compare: missing/errored formalization ("
                    + "; ".join(err_parts)
                    + ")"
                )

            if args.dry_run:
                raw = json.dumps({"justification": "Dry run.", "winner": "tie"})
            else:
                raw = run_claude(
                    prompt,
                    system_prompt=templates["compare_system"],
                    model=judge_model,
                    timeout=timeout,
                )

            parsed = parse_json_output(raw)
            winner_raw = str(parsed.get("winner", "")).strip().upper()
            result["winner_raw"] = winner_raw
            result["justification"] = str(parsed.get("justification", "")).strip()

            # Normalize winner based on presentation order
            if winner_raw == "TIE":
                result["winner_normalized"] = "tie"
                result["score"] = 0
            elif winner_raw == "A":
                if order == "original":
                    result["winner_normalized"] = task["version_a"]
                    result["score"] = 1  # version_a wins
                else:
                    result["winner_normalized"] = task["version_b"]
                    result["score"] = -1  # version_b wins
            elif winner_raw == "B":
                if order == "original":
                    result["winner_normalized"] = task["version_b"]
                    result["score"] = -1
                else:
                    result["winner_normalized"] = task["version_a"]
                    result["score"] = 1
            else:
                raise ValueError(f"Invalid winner value: {winner_raw}")

        except Exception as exc:
            result["error"] = str(exc)

        result["status"] = "error" if result.get("error") else "ok"
        return result

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=max(1, parallelism)
    ) as executor:
        futures = {
            executor.submit(_process_compare, task): task
            for task in tasks
        }
        for future in concurrent.futures.as_completed(futures):
            task = futures[future]
            result = future.result()
            with io_lock:
                completed += 1
                append_jsonl(partial_path, result)
                status = result["status"]
                if status == "error":
                    phase_error_count += 1
                winner = result.get("winner_normalized", "?")
                error_suffix = (
                    f" error={result['error']}" if status == "error" else ""
                )
                print(
                    f"[compare {completed}/{total}] {status} "
                    f"{task['version_a']} vs {task['version_b']} "
                    f"text={task['text_id']} run={task['run_index']} "
                    f"winner={winner}{error_suffix}",
                    flush=True,
                )
                emit_phase_progress(
                    progress_file=progress_file,
                    phase="compare",
                    status="running",
                    total=total,
                    completed=completed,
                    checkpointed=len(checkpoint_ids),
                    errors=phase_error_count,
                    started_at_utc=phase_started_at,
                    started_perf=phase_started_perf,
                    run_id=run_dir.name,
                    run_dir=str(run_dir),
                    message=(
                        f"{task['version_a']} vs {task['version_b']} "
                        f"/ {task['text_id']} -> {winner}"
                    ),
                )

    all_comparisons: list[dict[str, Any]] = []
    if partial_path.exists():
        all_comparisons = read_jsonl(partial_path)
    all_comparisons.sort(key=lambda r: (
        str(r.get("version_a", "")),
        str(r.get("version_b", "")),
        str(r.get("text_id", "")),
        int(r.get("run_index") or 0),
    ))
    write_jsonl(final_path, all_comparisons)

    summary = summarize_comparisons(all_comparisons)
    write_json(compare_run_dir / "compare_summary.json", summary)
    error_count = sum(1 for row in all_comparisons if row.get("error"))

    print(f"\nComparison complete. {len(all_comparisons)} rows.", flush=True)
    print(f"Artifacts: {compare_run_dir}", flush=True)

    emit_phase_progress(
        progress_file=progress_file,
        phase="compare",
        status="error" if error_count > 0 else "done",
        total=total,
        completed=completed,
        checkpointed=len(checkpoint_ids),
        errors=error_count,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_dir.name,
        run_dir=str(run_dir),
        message="Compare complete",
    )

    if error_count > 0 and args.fail_on_error:
        return 2
    return 0


def summarize_comparisons(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize pairwise comparison results."""
    by_pair: dict[str, dict[str, Any]] = {}

    for row in rows:
        if row.get("error"):
            continue
        pair_key = f"{row.get('version_a', '')} vs {row.get('version_b', '')}"
        if pair_key not in by_pair:
            by_pair[pair_key] = {
                "version_a": row.get("version_a", ""),
                "version_b": row.get("version_b", ""),
                "a_wins": 0,
                "b_wins": 0,
                "ties": 0,
                "total": 0,
                "scores": [],
            }
        stats = by_pair[pair_key]
        stats["total"] += 1
        score = row.get("score", 0)
        stats["scores"].append(score)
        if score > 0:
            stats["a_wins"] += 1
        elif score < 0:
            stats["b_wins"] += 1
        else:
            stats["ties"] += 1

    pair_summaries: list[dict[str, Any]] = []
    for pair_key, stats in by_pair.items():
        avg_score = (
            round(sum(stats["scores"]) / len(stats["scores"]), 4)
            if stats["scores"] else None
        )
        pair_summaries.append({
            "pair": pair_key,
            "version_a": stats["version_a"],
            "version_b": stats["version_b"],
            "a_wins": stats["a_wins"],
            "b_wins": stats["b_wins"],
            "ties": stats["ties"],
            "total": stats["total"],
            "avg_score": avg_score,
            "a_win_rate": round(stats["a_wins"] / stats["total"], 4) if stats["total"] else None,
        })

    return {
        "pair_summaries": pair_summaries,
        "total_comparisons": len(rows),
        "total_errors": sum(1 for r in rows if r.get("error")),
    }


# --- aggregate subcommand ---

def run_aggregate(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    compare_cfg = config.get("compare", {})

    run_dir = pathlib.Path(args.run_dir)
    if not run_dir.exists():
        raise FileNotFoundError(f"Run directory not found: {run_dir}")

    progress_file = resolve_progress_file(args.progress_file)
    phase_started_at = utc_now_iso()
    phase_started_perf = time.perf_counter()
    phase_total = 1

    emit_phase_progress(
        progress_file=progress_file,
        phase="aggregate",
        status="running",
        total=phase_total,
        completed=0,
        checkpointed=0,
        errors=0,
        started_at_utc=phase_started_at,
        started_perf=phase_started_perf,
        run_id=run_dir.name,
        run_dir=str(run_dir),
        message="Building aggregate summary",
    )

    try:
        grades_path = None
        grades_rel = None
        grade_dirs = (
            sorted(
                [d for d in (run_dir / "grades").iterdir() if d.is_dir()],
                reverse=True,
            )
            if (run_dir / "grades").exists()
            else []
        )
        for gd in grade_dirs:
            candidate = gd / "grades.jsonl"
            if candidate.exists():
                grades_path = candidate
                grades_rel = str(gd.relative_to(run_dir))
                break
        if not grades_path:
            raise FileNotFoundError("No grades.jsonl found in run directory.")

        grade_rows = read_jsonl(grades_path)
        grade_summary = summarize_grades(grade_rows)

        compare_path = None
        compare_rows: list[dict[str, Any]] = []
        compare_summary: dict[str, Any] = {}
        comparisons_rel = None
        compare_dirs = (
            sorted(
                [d for d in (run_dir / "comparisons").iterdir() if d.is_dir()],
                reverse=True,
            )
            if (run_dir / "comparisons").exists()
            else []
        )
        for cd in compare_dirs:
            candidate = cd / "comparisons.jsonl"
            if candidate.exists():
                compare_path = candidate
                compare_rows = read_jsonl(candidate)
                compare_summary = summarize_comparisons(compare_rows)
                comparisons_rel = str(cd.relative_to(run_dir))
                break

        def _read_optional_meta(path: pathlib.Path, label: str) -> tuple[dict[str, Any] | None, str | None]:
            if not path.exists():
                return None, None
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                return None, f"Unreadable metadata file {label}: {exc}"
            if not isinstance(doc, dict):
                return None, f"Invalid metadata file {label}: expected a JSON object."
            return doc, None

        meta_errors: list[str] = []
        missing_metadata: list[str] = []
        collect_meta, err = _read_optional_meta(run_dir / "collect_meta.json", "collect_meta.json")
        if err:
            meta_errors.append(err)
        elif collect_meta is None:
            missing_metadata.append("collect_meta.json")

        grade_meta_label = f"{grades_rel}/grade_meta.json"
        grade_meta, err = _read_optional_meta(grades_path.parent / "grade_meta.json", grade_meta_label)
        if err:
            meta_errors.append(err)
        elif grade_meta is None:
            missing_metadata.append(grade_meta_label)

        compare_meta: dict[str, Any] | None = None
        if compare_path is not None and comparisons_rel is not None:
            compare_meta_label = f"{comparisons_rel}/compare_meta.json"
            compare_meta, err = _read_optional_meta(compare_path.parent / "compare_meta.json", compare_meta_label)
            if err:
                meta_errors.append(err)
            elif compare_meta is None:
                missing_metadata.append(compare_meta_label)

        grade_row_rubrics = sorted(
            {
                str(r["rubric"]).strip()
                for r in grade_rows
                if r.get("rubric") is not None and str(r.get("rubric")).strip()
            }
        )
        compare_row_rubrics = sorted(
            {
                str(r["rubric"]).strip()
                for r in compare_rows
                if r.get("rubric") is not None and str(r.get("rubric")).strip()
            }
        )
        grade_meta_rubric = (
            str(grade_meta["rubric"]).strip()
            if isinstance(grade_meta, dict) and grade_meta.get("rubric")
            else None
        )
        compare_meta_rubric = (
            str(compare_meta["rubric"]).strip()
            if isinstance(compare_meta, dict) and compare_meta.get("rubric")
            else None
        )
        grade_rubric = grade_meta_rubric or (grade_row_rubrics[0] if len(grade_row_rubrics) == 1 else None)
        compare_rubric = compare_meta_rubric or (compare_row_rubrics[0] if len(compare_row_rubrics) == 1 else None)

        rubric_mismatches: list[str] = []
        if len(grade_row_rubrics) > 1:
            rubric_mismatches.append(
                f"grades.jsonl ({grades_rel}) mixes multiple row-level rubrics: {grade_row_rubrics}"
            )
        if grade_meta_rubric and any(r != grade_meta_rubric for r in grade_row_rubrics):
            rubric_mismatches.append(
                f"grade_meta.json rubric {grade_meta_rubric!r} disagrees with grades.jsonl row rubrics {grade_row_rubrics}"
            )
        if len(compare_row_rubrics) > 1:
            rubric_mismatches.append(
                f"comparisons.jsonl ({comparisons_rel}) mixes multiple row-level rubrics: {compare_row_rubrics}"
            )
        if compare_meta_rubric and any(r != compare_meta_rubric for r in compare_row_rubrics):
            rubric_mismatches.append(
                f"compare_meta.json rubric {compare_meta_rubric!r} disagrees with comparisons.jsonl row rubrics {compare_row_rubrics}"
            )
        if grade_rubric and compare_rubric and grade_rubric != compare_rubric:
            rubric_mismatches.append(
                f"Rubric mismatch between grades ({grade_rubric!r} in {grades_rel}) "
                f"and comparisons ({compare_rubric!r} in {comparisons_rel})."
            )

        collect_dry = (
            bool(collect_meta["dry_run"])
            if isinstance(collect_meta, dict) and "dry_run" in collect_meta and collect_meta["dry_run"] is not None
            else None
        )
        grade_dry = (
            bool(grade_meta["dry_run"])
            if isinstance(grade_meta, dict) and "dry_run" in grade_meta and grade_meta["dry_run"] is not None
            else None
        )
        compare_dry = (
            bool(compare_meta["dry_run"])
            if isinstance(compare_meta, dict) and "dry_run" in compare_meta and compare_meta["dry_run"] is not None
            else None
        )
        dry_run_by_phase: dict[str, bool | None] = {
            "collect": collect_dry,
            "grades": grade_dry,
            "comparisons": compare_dry,
        }
        known_dry = {k: v for k, v in dry_run_by_phase.items() if v is not None}
        mode_mismatches: list[str] = []
        if len(set(known_dry.values())) > 1:
            mode_mismatches.append(
                f"dry_run mode mismatch across phases (cannot combine dry_run and live artifacts): {known_dry}"
            )
        dry_run_summary: bool | None = (
            True if any(known_dry.values()) else (False if known_dry else None)
        )

        allow_mixed_rubrics = bool(getattr(args, "allow_mixed_rubrics", False))
        rubric_mismatch = bool(rubric_mismatches)
        mode_mismatch = bool(mode_mismatches)
        mismatches = meta_errors + mode_mismatches + rubric_mismatches

        if meta_errors:
            raise ValueError(
                "Cannot aggregate run with unreadable metadata:\n"
                + "\n".join(f"  - {m}" for m in meta_errors)
            )
        if mode_mismatch:
            raise ValueError(
                "Cannot aggregate run with incompatible execution modes:\n"
                + "\n".join(f"  - {m}" for m in mode_mismatches)
            )
        if rubric_mismatch and not allow_mixed_rubrics:
            raise ValueError(
                "Cannot aggregate run with mismatched evaluation rubrics:\n"
                + "\n".join(f"  - {m}" for m in rubric_mismatches)
                + "\nUse matching grade/compare rubrics, or pass --allow-mixed-rubrics to aggregate with explicit disclosure."
            )

        rubrics_summary: dict[str, str | None] = {
            "grades": grade_rubric,
            "comparisons": compare_rubric,
        }
        provenance: dict[str, Any] = {
            "collect": (
                {
                    "dry_run": collect_dry,
                    "model": collect_meta.get("model"),
                    "assembly_revision": collect_meta.get("assembly_revision"),
                    "run_fingerprint": collect_meta.get("run_fingerprint"),
                }
                if isinstance(collect_meta, dict)
                else None
            ),
            "grades": {
                "dir": grades_rel,
                "rubric": grade_rubric,
                "row_rubrics": grade_row_rubrics,
                "dry_run": grade_dry,
                "judge_model": grade_meta.get("judge_model") if isinstance(grade_meta, dict) else None,
                "pass_indicators": grade_meta.get("pass_indicators") if isinstance(grade_meta, dict) else None,
                "run_fingerprint": grade_meta.get("run_fingerprint") if isinstance(grade_meta, dict) else None,
            },
            "comparisons": (
                {
                    "dir": comparisons_rel,
                    "rubric": compare_rubric,
                    "row_rubrics": compare_row_rubrics,
                    "dry_run": compare_dry,
                    "judge_model": compare_meta.get("judge_model") if isinstance(compare_meta, dict) else None,
                    "pass_indicators": compare_meta.get("pass_indicators") if isinstance(compare_meta, dict) else None,
                    "run_fingerprint": compare_meta.get("run_fingerprint") if isinstance(compare_meta, dict) else None,
                }
                if compare_path is not None
                else None
            ),
            "missing_metadata": missing_metadata,
            "rubric_mismatch": rubric_mismatch,
            "mode_mismatch": mode_mismatch,
            "mismatches": mismatches,
            "allow_mixed_rubrics": allow_mixed_rubrics,
        }

        ablation_impact: list[dict[str, Any]] = []
        if compare_summary.get("pair_summaries"):
            for pair in compare_summary["pair_summaries"]:
                va = pair.get("version_a", "")
                vb = pair.get("version_b", "")
                match_a = re.match(r"^v\d+_no_(.+)$", va)
                match_b = re.match(r"^v\d+_no_(.+)$", vb)
                if match_b and not match_a:
                    section = match_b.group(1)
                    full_v, abl_v = va, vb
                    full_wins, abl_wins = pair["a_wins"], pair["b_wins"]
                    avg_score = pair["avg_score"]
                elif match_a and not match_b:
                    section = match_a.group(1)
                    full_v, abl_v = vb, va
                    full_wins, abl_wins = pair["b_wins"], pair["a_wins"]
                    avg_score = (
                        round(-pair["avg_score"], 4)
                        if pair["avg_score"] is not None
                        else None
                    )
                else:
                    continue

                ablation_impact.append({
                    "section": section,
                    "version_a": full_v,
                    "version_b": abl_v,
                    "a_wins": full_wins,
                    "b_wins": abl_wins,
                    "ties": pair["ties"],
                    "total": pair["total"],
                    "avg_score": avg_score,
                    "net_impact": full_wins - abl_wins,
                    "impact_label": (
                        "section helps" if full_wins > abl_wins
                        else "section hurts" if abl_wins > full_wins
                        else "no net effect"
                    ),
                })

        per_type: dict[str, dict[str, float]] = {}
        for entry in grade_summary.get("leaderboard", []):
            vid = entry["version_id"]
            per_type[vid] = entry.get("type_breakdown", {})

        aggregate = {
            "leaderboard": grade_summary.get("leaderboard", []),
            "per_type_breakdown": per_type,
            "comparison_pairs": compare_summary.get("pair_summaries", []),
            "ablation_impact": ablation_impact,
            "total_formalizations": grade_summary.get("total_records", 0),
            "total_comparisons": compare_summary.get("total_comparisons", 0),
            "rubrics": rubrics_summary,
            "dry_run": dry_run_summary,
            "dry_run_by_phase": dry_run_by_phase,
            "rubric_mismatch": rubric_mismatch,
            "mode_mismatch": mode_mismatch,
            "provenance": provenance,
        }

        agg_dir = run_dir / "aggregate"
        agg_dir.mkdir(parents=True, exist_ok=True)
        write_json(agg_dir / "aggregate_summary.json", aggregate)

        # Leaderboard CSV
        _write_leaderboard_csv(agg_dir / "leaderboard.csv", grade_summary.get("leaderboard", []))

        # Run manifest for the viewer (subdirectory discovery)
        manifest: dict[str, Any] = {
            "run_id": run_dir.name,
            "rubrics": rubrics_summary,
            "dry_run": dry_run_summary,
            "rubric_mismatch": rubric_mismatch,
            "mode_mismatch": mode_mismatch,
            "provenance": provenance,
        }
        if grades_rel:
            manifest["grades_dir"] = grades_rel
        if comparisons_rel:
            manifest["comparisons_dir"] = comparisons_rel
        write_json(run_dir / "run_manifest.json", manifest)

        print("Aggregate complete.", flush=True)
        print(f"Artifacts: {agg_dir}", flush=True)
        print(
            f"Provenance: rubrics={rubrics_summary}, dry_run={dry_run_summary}, "
            f"dry_run_by_phase={dry_run_by_phase}",
            flush=True,
        )
        if rubric_mismatch:
            print(
                "WARNING: Aggregated with --allow-mixed-rubrics despite mismatch: "
                + "; ".join(rubric_mismatches),
                file=sys.stderr,
                flush=True,
            )
        _print_leaderboard(grade_summary.get("leaderboard", []))

        if ablation_impact:
            print("\nAblation Impact:")
            for ai in sorted(ablation_impact, key=lambda x: x.get("net_impact", 0), reverse=True):
                label = f"{ai['version_a']} - {ai['section']}"
                print(
                    f"  {label:40s}  "
                    f"net={ai['net_impact']:+d}  "
                    f"(full wins {ai['a_wins']}, ablated wins {ai['b_wins']}, "
                    f"ties {ai['ties']})  → {ai['impact_label']}",
                    flush=True,
                )

        emit_phase_progress(
            progress_file=progress_file,
            phase="aggregate",
            status="done",
            total=phase_total,
            completed=phase_total,
            checkpointed=0,
            errors=0,
            started_at_utc=phase_started_at,
            started_perf=phase_started_perf,
            run_id=run_dir.name,
            run_dir=str(run_dir),
            message="Aggregate complete",
        )
        return 0
    except Exception as exc:
        emit_phase_progress(
            progress_file=progress_file,
            phase="aggregate",
            status="error",
            total=phase_total,
            completed=phase_total,
            checkpointed=0,
            errors=1,
            started_at_utc=phase_started_at,
            started_perf=phase_started_perf,
            run_id=run_dir.name,
            run_dir=str(run_dir),
            message=str(exc),
        )
        raise


def _write_leaderboard_csv(
    path: pathlib.Path,
    leaderboard: list[dict[str, Any]],
) -> None:
    fieldnames = [
        "rank", "version_id", "version_name", "avg_score",
        "interrogation_ready_rate", "score_0", "score_1", "score_2",
        "scored_count", "error_count",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for rank, entry in enumerate(leaderboard, 1):
            writer.writerow({
                "rank": rank,
                "version_id": entry["version_id"],
                "version_name": entry.get("version_name", ""),
                "avg_score": entry.get("avg_score", ""),
                "interrogation_ready_rate": entry.get("interrogation_ready_rate", ""),
                "score_0": entry.get("score_0", 0),
                "score_1": entry.get("score_1", 0),
                "score_2": entry.get("score_2", 0),
                "scored_count": entry.get("scored_count", 0),
                "error_count": entry.get("error_count", 0),
            })


def _print_leaderboard(leaderboard: list[dict[str, Any]]) -> None:
    print("\nLeaderboard:")
    print(f"{'Rank':<6}{'Version':<40}{'Avg':>6}{'IR%':>8}"
          f"{'0':>5}{'1':>5}{'2':>5}{'Err':>5}")
    print("-" * 80)
    for rank, entry in enumerate(leaderboard, 1):
        avg = entry.get("avg_score")
        avg_str = f"{avg:.2f}" if isinstance(avg, (int, float)) else "n/a"
        ir = entry.get("interrogation_ready_rate")
        ir_str = f"{ir:.2%}" if isinstance(ir, (int, float)) else "n/a"
        print(
            f"{rank:<6}{entry['version_id']:<40}{avg_str:>6}{ir_str:>8}"
            f"{entry.get('score_0', 0):>5}{entry.get('score_1', 0):>5}"
            f"{entry.get('score_2', 0):>5}{entry.get('error_count', 0):>5}"
        )


# --- CLI ---

def _load_config(path: str) -> dict[str, Any]:
    config_path = pathlib.Path(path)
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _split_csv(value: str) -> list[str]:
    if not value or not value.strip():
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clear Reason formalization quality evaluation pipeline."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # -- collect --
    collect = subparsers.add_parser(
        "collect",
        help="Formalize test texts under each prompt version.",
    )
    collect.add_argument("--config", default="config.json")
    collect.add_argument("--corpus", default="",
                         help="Path to test_corpus.json (default from config).")
    collect.add_argument("--versions", default="",
                         help="Path to prompt_versions.json (default from config).")
    collect.add_argument("--model", default="",
                         help="Model for formalization (default from config).")
    collect.add_argument("--output-dir", default="runs")
    collect.add_argument("--run-id", default="")
    collect.add_argument("--num-runs", type=int, default=0,
                         help="Number of independent repeats (default from config).")
    collect.add_argument("--version-filter", default="",
                         help="Comma-separated version IDs to include.")
    collect.add_argument("--type-filter", default="",
                         help="Comma-separated reasoning type IDs to include.")
    collect.add_argument("--corpus-extra", default="",
                         help="Additional corpus file(s) to merge, comma-separated.")
    collect.add_argument("--limit", type=int, default=0,
                         help="Max texts per reasoning type (0 = all). Useful for smoke tests.")
    collect.add_argument(
        "--raw-prompt",
        action="store_true",
        default=False,
        help="Send text_entry['text'] directly without prepending 'Formalize the following text:'.",
    )
    collect.add_argument(
        "--assembly-mode",
        choices=list(VALID_ASSEMBLY_MODES),
        default="current",
        help=(
            "Prompt assembly mode: 'current' (revision 2, unwraps outer markdown copy block "
            "omitting wrapper H1 heading) or 'legacy' (revision 1-legacy, exact ebfbe86 replay)."
        ),
    )
    collect.add_argument("--dry-run", action="store_true")
    collect.add_argument("--resume", action="store_true")
    collect.add_argument("--fail-on-error", action="store_true", default=True)
    collect.add_argument("--no-fail-on-error", dest="fail_on_error",
                         action="store_false")
    collect.add_argument(
        "--progress-file",
        default="",
        help="Optional JSON file to receive live phase progress updates.",
    )

    # -- grade --
    grade = subparsers.add_parser(
        "grade",
        help="Socratic evaluation of collected formalizations.",
    )
    grade.add_argument("--config", default="config.json")
    grade.add_argument("--responses-file", default="",
                       help="Path to formalizations.jsonl from a collect run.")
    grade.add_argument("--judge-model", default="")
    grade.add_argument("--grade-id", default="")
    grade.add_argument(
        "--rubric",
        choices=["socratic", "v4_b5", "bullshit", "logic_book"],
        default="socratic",
        help="Evaluation rubric preset (default: socratic).",
    )
    grade.add_argument(
        "--pass-indicators",
        action="store_true",
        default=False,
        help="Include good_formalization_indicators as reference check in judge prompt.",
    )
    grade.add_argument("--dry-run", action="store_true")
    grade.add_argument("--resume", action="store_true")
    grade.add_argument("--fail-on-error", action="store_true", default=True)
    grade.add_argument("--no-fail-on-error", dest="fail_on_error",
                       action="store_false")
    grade.add_argument(
        "--progress-file",
        default="",
        help="Optional JSON file to receive live phase progress updates.",
    )

    # -- compare --
    compare = subparsers.add_parser(
        "compare",
        help="Pairwise blinded comparison of prompt versions.",
    )
    compare.add_argument("--config", default="config.json")
    compare.add_argument("--responses-file", default="",
                         help="Path to formalizations.jsonl.")
    compare.add_argument("--judge-model", default="")
    compare.add_argument("--pair", default="",
                         help="Single pair to compare: 'version_a,version_b'.")
    compare.add_argument("--compare-id", default="")
    compare.add_argument("--parallelism", type=int, default=0,
                         help="Max concurrent compare tasks (default from config).")
    compare.add_argument(
        "--rubric",
        choices=["socratic", "v4_b5", "bullshit", "logic_book"],
        default="socratic",
        help="Comparison rubric preset (default: socratic).",
    )
    compare.add_argument(
        "--pass-indicators",
        action="store_true",
        default=False,
        help="Include good_formalization_indicators as reference check in compare prompt.",
    )
    compare.add_argument("--dry-run", action="store_true")
    compare.add_argument("--resume", action="store_true")
    compare.add_argument("--fail-on-error", action="store_true", default=True)
    compare.add_argument("--no-fail-on-error", dest="fail_on_error",
                         action="store_false")
    compare.add_argument(
        "--progress-file",
        default="",
        help="Optional JSON file to receive live phase progress updates.",
    )

    # -- aggregate --
    aggregate = subparsers.add_parser(
        "aggregate",
        help="Aggregate grades and comparisons into leaderboard.",
    )
    aggregate.add_argument("--config", default="config.json")
    aggregate.add_argument("--run-dir", required=True,
                           help="Path to a collect run directory.")
    aggregate.add_argument(
        "--allow-mixed-rubrics",
        action="store_true",
        default=False,
        help="Allow aggregating grades and comparisons with differing rubrics (disclosed in output).",
    )
    aggregate.add_argument(
        "--progress-file",
        default="",
        help="Optional JSON file to receive live phase progress updates.",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "collect":
        return run_collect(args)
    elif args.command == "grade":
        return run_grade(args)
    elif args.command == "compare":
        return run_compare(args)
    elif args.command == "aggregate":
        return run_aggregate(args)
    else:
        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
