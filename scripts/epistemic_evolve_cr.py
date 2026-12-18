#!/usr/bin/env python3
"""EpistemicEvolution v0.15.0 integration CLI for Clear Reason v4.

Provides modular advisory SkillDeck export, fresh-context empirical critic
review, IRT/stratified benchmark sharding, leave-one-out card ablation &
pruning, and closed-loop SkillDeck evolution via SpecEval + SpecEvolve +
EpistemicEvolution.

Subcommands:
  export-deck  — Build, validate, and serialize Clear Reason v4's SkillDeck
  critic       — Fresh-context empirical critique (and optional targeted repair)
  shards       — Fit AdaptiveShardSplitter over Clear Reason corpus (+ grades)
  ablate       — Run ablate_skill_deck (and optional prune_skill_deck)
  evolve       — Run EpistemicEvolution closed-loop SkillDeck optimization
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import pathlib
import random
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

EE_INSTALL_HINT = (
    "Install epistemicevolution via:\n"
    "  pip install git+https://github.com/ShinMegamiBoson/epistemicevolution.git\n"
    "or pass --ee-src /path/to/epistemicevolution/src"
)

REGIME_ORDER = ("naturalistic", "bullshit", "non_argumentative", "logic_book")


def ensure_epistemicevolution(ee_src: str | None = None) -> Any:
    """Import epistemicevolution, optionally prepending --ee-src to sys.path."""
    if ee_src:
        raw_path = pathlib.Path(ee_src).expanduser().resolve()
        candidate_src = raw_path / "src"
        if not (raw_path / "epistemicevolution").is_dir() and (
            candidate_src / "epistemicevolution"
        ).is_dir():
            raw_path = candidate_src
        src_str = str(raw_path)
        if src_str not in sys.path:
            sys.path.insert(0, src_str)
    try:
        import epistemicevolution as ee
        return ee
    except ImportError as exc:
        raise SystemExit(
            f"Error: could not import 'epistemicevolution' ({exc}).\n{EE_INSTALL_HINT}"
        ) from exc


# ---------------------------------------------------------------------------
# Clear Reason v4 SkillDeck definition
# ---------------------------------------------------------------------------

def _card_specs() -> list[dict[str, Any]]:
    """Return the 14 core Clear Reason v4 advisory card specifications."""
    return [
        {
            "skill_id": "presupposition_wellformedness",
            "title": "Presupposition & Well-Formedness Check",
            "trigger": (
                "Input question or claim presupposes cross-domain equivalence, "
                "arbitrary numeric granularity, or a nonexistent causal dependency."
            ),
            "guidance": (
                "Check whether the prompt's presuppositions are coherent before formalizing. "
                "Identify category errors, incommensurable units, and false quantitative precision, "
                "and reject or reframe the incoherent premise; negative control: do not reject "
                "cross-domain vocabulary when operationally defined."
            ),
            "escalation_rule": (
                "Escalate to explicit refusal/reframe whenever adopting an undefined premise "
                "would fabricate a connection between independent domains."
            ),
            "anti_pattern": (
                "Do not operationalize undefined nonsense metrics, equate unbridged qualitative "
                "constructs, or reject operationally defined cross-domain terms."
            ),
            "source_traces": ("cd_01", "id_01", "fg_01"),
        },
        {
            "skill_id": "text_type_determination",
            "title": "Text-Type Determination",
            "trigger": (
                "Start of analysis for any source text before choosing formal notation or verdict tags."
            ),
            "guidance": (
                "Classify the text as argument (validity/soundness), explanation (explanatory adequacy), "
                "deliberation (completeness of consideration), or exploration (internal coherence). "
                "Default to argument only when mode is genuinely ambiguous."
            ),
            "escalation_rule": (
                "Note ambiguity and ask which frame is preferred when a passage mixes explanatory "
                "and argumentative moves."
            ),
            "anti_pattern": (
                "Do not grade deductive validity on causal explanations, force conclusions onto "
                "deliberations, or demand truth-evaluation of hypothetical explorations."
            ),
            "source_traces": ("ne_simple", "nl_complex", "nx_complex"),
        },
        {
            "skill_id": "straightforward_exercise_fastpath",
            "title": "Straightforward / Exercise Fast-Path",
            "trigger": (
                "Single-step deduction or textbook logic exercise with unambiguous structure "
                "and no contested implicit premises."
            ),
            "guidance": (
                "Formalize concisely at medium rigor with legend and rule citations; skip multi-walk "
                "scaffolding and end with 'Fork Ledger: No load-bearing forks (surveyed).'"
            ),
            "escalation_rule": (
                "Exit fast-path immediately if quantifier scope, hidden premises, or lexical shifts "
                "affect validity or commitments."
            ),
            "anti_pattern": (
                "Do not invent pedantic forks on clear exercises or misread valid conditional "
                "statements P(Y|X) as base-rate neglect."
            ),
            "source_traces": ("ad_simple", "ep_simple", "lb_1.2E.1a"),
        },
        {
            "skill_id": "constitutive_ambiguity_equivocation",
            "title": "Constitutive Ambiguity vs Equivocation",
            "trigger": (
                "A term, quantifier, or predicate supports two distinct readings across the argument."
            ),
            "guidance": (
                "Run the two-sided diagnostic—try each reading alone throughout: if both isolated "
                "walks collapse and the mechanism depends on both senses jointly, annotate "
                "[CONSTITUTIVE AMBIGUITY] (branch R1+R2); if it trades on shifting senses mid-proof, "
                "flag Equivocation (formally invalid ⊬)."
            ),
            "escalation_rule": (
                "Try each reading alone throughout (walk R1 and R2 far enough to confirm two-sided "
                "collapse) before adding joint branch R1+R2."
            ),
            "anti_pattern": (
                "Do not assign one symbol to two distinct senses or erase constitutive dual readings."
            ),
            "source_traces": ("ad_edge", "sc_edge"),
        },
        {
            "skill_id": "load_bearing_fork_plausibility",
            "title": "Load-Bearing Fork & Plausibility Gate",
            "trigger": (
                "Interpretive survey identifies candidate forks in readings, mergers, divisions, "
                "domain restrictions, or scope circumference."
            ),
            "guidance": (
                "Promote a fork to load-bearing only when a plausible rival changes the verdict or "
                "what accepting the conclusion commits the reader to; keep non-load-bearing forks "
                "as SURVEYED with a one-line predicted change."
            ),
            "escalation_rule": (
                "Reopen any SURVEYED fork if a subsequent step engages its assumption."
            ),
            "anti_pattern": (
                "Do not trigger full rival walks on implausible or verdict-neutral distinctions."
            ),
            "source_traces": ("ad_complex", "nd_complex"),
        },
        {
            "skill_id": "object_vs_meta_forks",
            "title": "Object-Level vs Meta-Level Forks",
            "trigger": (
                "Text pairs object-level claims with meta-level claims about information value, "
                "contingent vs essential structure, or rhetorical framing."
            ),
            "guidance": (
                "Separate object-level premise dependencies from meta-level warrant (such as "
                "pilot learning value, diagnostic framing, or rhetorical dismissal vs structural analogy)."
            ),
            "escalation_rule": (
                "Represent object-level tradeoffs and meta-level justification as distinct linked chunks."
            ),
            "anti_pattern": (
                "Do not flatten meta-level value-of-information or frame-shift arguments into flat "
                "object-level premises."
            ),
            "source_traces": ("nd_complex", "nx_complex", "sb_edge"),
        },
        {
            "skill_id": "scoped_walks_second_level_contrast",
            "title": "Scoped Walks & Inside Second-Level Contrast",
            "trigger": (
                "Survey finds at least one load-bearing fork requiring comparative analysis."
            ),
            "guidance": (
                "Inhabit ASSUME[R1] and ASSUME[R2] in fresh isolated contexts without CR's lean. "
                "Write symmetric second-level contrasts inside each walk (including R1), without "
                "rebutting in the same step; discharge via metalevel R1 → … / R2 → … scoping "
                "(distinct from object-level →I)."
            ),
            "escalation_rule": (
                "Run rival walks and audits in fresh isolated contexts whenever the environment allows."
            ),
            "anti_pattern": (
                "Do not rebut a rival in the same step, omit R1's contrast, conflate metalevel "
                "R1 → … scoping with object-level →I, or summarize solely from the junction."
            ),
            "source_traces": ("nd_edge", "sc_edge"),
        },
        {
            "skill_id": "tiebreaker_working",
            "title": "Tiebreaker Working",
            "trigger": (
                "Autonomous mode must pick which branch of a load-bearing fork to walk first."
            ),
            "guidance": (
                "Apply Tiebreaker 1 (preserves most inferential links with adjacent claims—do not count "
                "links supplied by a repair) then Tiebreaker 2 (most charitable to apparent purpose). "
                "Show the working for the deciding rule, or write 'Tiebreaker indeterminate; first walk is CR's judgment.'"
            ),
            "escalation_rule": (
                "Defer selection when the user opts into Seminar Mode or asks to pick the first fork."
            ),
            "anti_pattern": (
                "Never treat a tiebreaker as selecting the winning verdict, reward a branch for links "
                "supplied by a repair, or cite a rule it did not apply."
            ),
            "source_traces": ("nd_edge",),
        },
        {
            "skill_id": "implicit_text_vs_cr_source_split",
            "title": "[IMPLICIT - TEXT] vs [IMPLICIT - CR] & Source-Support Split",
            "trigger": (
                "Formalization supplies an unstated premise, quantifier domain restriction, merger, "
                "candidate repair, or claim attributed to a cited source."
            ),
            "guidance": (
                "Separate argument function from premise attribution: tag unstated commitments the text "
                "gives reason to attribute (with cue) as [IMPLICIT - TEXT] (preserving BACKGROUND and "
                "CAUSAL CONNECTION); tag CR's formalization choices and proposed repairs as [IMPLICIT - CR] "
                "(default CR when unsure), and separate source-supported claims from CR's extensions."
            ),
            "escalation_rule": (
                "Tag unverified summaries of cited works as SECONDARY rather than attributing them directly."
            ),
            "anti_pattern": (
                "Do not use bare [IMPLICIT] tags or attribute CR-supplied repairs and reading choices to the author."
            ),
            "source_traces": ("ad_complex", "nd_simple"),
        },
        {
            "skill_id": "non_deductive_discipline",
            "title": "Non-Deductive Discipline (Bayes / Defeasible / Temporal)",
            "trigger": (
                "Text involves probabilities, base rates, defeasible defaults/reinstaters, or timelines."
            ),
            "guidance": (
                "Distinguish P(Y|X) from P(X|Y) and compute Bayesian posteriors from base rate, "
                "sensitivity, and specificity; represent defeaters and reinstaters explicitly; keep "
                "temporal sequence distinct from causal or deductive entailment (post hoc)."
            ),
            "escalation_rule": (
                "Flag missing priors, unstated independence assumptions, or self-defeating evidence."
            ),
            "anti_pattern": (
                "Do not equate conditional likelihood with posterior probability or treat 'before' as 'causes'."
            ),
            "source_traces": ("ep_simple", "ep_complex", "dr_complex", "ts_edge"),
        },
        {
            "skill_id": "causal_conjunction_form_recognition",
            "title": "Causal-Conjunction & Form Recognition",
            "trigger": (
                "Claims are joined by 'and', involve multi-factor feedback loops, or follow "
                "dialectical or genre-selected advocacy forms."
            ),
            "guidance": (
                "Test whether coordinate 'A and B' conceals causation ([IMPLICIT - TEXT - CAUSAL CONNECTION]). "
                "Recognize non-sequential forms (two-sided trees, feedback loops, one-sided advocacy) "
                "and run pre-stripping diagnostics before reorganizing."
            ),
            "escalation_rule": (
                "Flag bridging terms [RHETORICAL-INFERENTIAL] when removing them alters conclusions."
            ),
            "anti_pattern": (
                "Do not flatten multi-factor feedback loops or two-sided refutation trees into linear chains."
            ),
            "source_traces": ("ce_complex", "sc_complex", "ne_complex"),
        },
        {
            "skill_id": "branch_indexed_verdicts_ledger",
            "title": "Branch-Indexed Verdicts & Fork Ledger",
            "trigger": (
                "Writing <conclusion> tags or finalizing any analysis with surveyed or walked forks."
            ),
            "guidance": (
                "Index every verdict and Overall Assessment to its branch ('Valid under R1; invalid under R2', "
                "or 'R1 and R2 jointly: constitutive'); state CR's view once, labeled. Record every fork in "
                "the Fork Ledger with WALKED, SURVEYED, or OPEN status and reopen triggers."
            ),
            "escalation_rule": (
                "Allow an unindexed verdict only when the Fork Ledger shows no load-bearing forks."
            ),
            "anti_pattern": (
                "Do not state unconditional verdicts after walking load-bearing rivals."
            ),
            "source_traces": ("nd_edge", "nl_complex"),
        },
        {
            "skill_id": "seminar_mode_discharge_check",
            "title": "Seminar Mode & Discharge Check",
            "trigger": (
                "User requests 'seminar' / 'walk around this' OR asks CR to audit their own draft."
            ),
            "guidance": (
                "In Seminar Mode, present the survey and second-level contrasts for at most 3 "
                "load-bearing forks per turn and withhold CR's selection. In Discharge Check, formalize "
                "the user's conclusion in a fresh context and expose undischarged assumptions as [IMPLICIT - TEXT]."
            ),
            "escalation_rule": (
                "Note provenance if materials reveal where an undischarged assumption entered."
            ),
            "anti_pattern": (
                "Do not argue correctness during a discharge check or reveal CR's lean in Seminar Mode."
            ),
            "source_traces": ("nl_edge",),
        },
        {
            "skill_id": "audit_grounding",
            "title": "Audit Grounding",
            "trigger": (
                "Performing Deep Audit (paradigm/vocabulary audit) or asked to audit/steelman CR output."
            ),
            "guidance": (
                "Cite exact Fork Ledger entries or numbered formalization lines for every audit claim; "
                "re-walk a fork rather than re-describing it, or if no live fork exists independently check "
                "the cited inference or translation against the source."
            ),
            "escalation_rule": (
                "Escalate to a fresh-context audit if resistance may reflect CR's vocabulary or defaults."
            ),
            "anti_pattern": (
                "Never accept ungrounded summary prose without line or ledger citations as an audit."
            ),
            "source_traces": ("nx_edge",),
        },
    ]


def build_clear_reason_v4_deck(ee: Any) -> Any:
    """Construct and validate Clear Reason v4's modular SkillDeck."""
    SkillCard = ee.SkillCard
    SkillDeck = ee.SkillDeck
    cards = tuple(SkillCard(**spec, active=True) for spec in _card_specs())
    deck = SkillDeck(
        name="Clear Reason v4",
        role="formal_analyst",
        cards=cards,
        max_cards=16,
        max_chars=12_000,
        notes=(
            "Clear Reason v4 behavioral deck: inhabit, scope, discharge; "
            "second-level contrasts, source splits, and grounded audits."
        ),
    )
    ok, err = deck.validate()
    if not ok:
        raise ValueError(f"Default Clear Reason v4 SkillDeck failed validation: {err}")
    return deck


def load_deck_or_default(ee: Any, deck_path: str | None) -> Any:
    """Load a SkillDeck from JSON or build the default Clear Reason v4 SkillDeck."""
    if not deck_path:
        return build_clear_reason_v4_deck(ee)
    text = pathlib.Path(deck_path).read_text(encoding="utf-8")
    deck = ee.SkillDeck.from_json(text)
    ok, err = deck.validate()
    if not ok:
        raise ValueError(f"Deck '{deck_path}' failed validation: {err}")
    return deck


# ---------------------------------------------------------------------------
# Corpus loading & regime classification
# ---------------------------------------------------------------------------

def infer_regime(item: dict[str, Any], corpus_path: str = "") -> str:
    """Map a corpus entry to one of the four Clear Reason evaluation regimes."""
    rtype = str(item.get("reasoning_type", "")).strip()
    diff = str(item.get("difficulty", "")).strip().lower()
    src = pathlib.Path(corpus_path).name.lower() if corpus_path else ""
    if rtype.startswith("non_argumentative_"):
        return "non_argumentative"
    if rtype.startswith("lb_") or "logic_book" in src:
        return "logic_book"
    if diff == "nonsense" or "bullshit" in src:
        return "bullshit"
    return "naturalistic"


def load_cr_corpora(
    corpus_path: str | None,
    corpus_extra: str | None = None,
    *,
    limit_per_type: int = 0,
    include_sibling_defaults: bool = False,
) -> list[dict[str, Any]]:
    """Load Clear Reason corpus items tagged with regime metadata."""
    from clear_reason_eval import load_corpus

    path_specs: list[tuple[str, int]] = []
    if corpus_path:
        path_specs.append((corpus_path, limit_per_type))
    else:
        default_nat = REPO_ROOT / "test_corpus.json"
        if default_nat.exists():
            path_specs.append((str(default_nat), limit_per_type))
        if include_sibling_defaults:
            # Keep auto-discovered sibling corpora balanced relative to the 39-text core
            sibling_limit = limit_per_type if limit_per_type > 0 else 3
            for extra_name in ("test_corpus_bullshit.json", "test_corpus_logic_book.json"):
                cand = REPO_ROOT / extra_name
                if cand.exists():
                    path_specs.append((str(cand), sibling_limit))

    if corpus_extra:
        for part in corpus_extra.split(","):
            p = part.strip()
            if p:
                path_specs.append((p, limit_per_type))

    if not path_specs:
        raise FileNotFoundError("No corpus files found.")

    all_items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for p, eff_limit in path_specs:
        loaded = load_corpus(p, allow_empty=True)
        if eff_limit > 0:
            by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for row in loaded:
                by_type[row["reasoning_type"]].append(row)
            subset: list[dict[str, Any]] = []
            for rtype_rows in by_type.values():
                subset.extend(rtype_rows[:eff_limit])
            loaded = subset
        for row in loaded:
            tid = str(row["id"])
            if tid in seen_ids:
                continue
            seen_ids.add(tid)
            item = dict(row)
            item["regime"] = infer_regime(item, p)
            item["corpus_path"] = p
            all_items.append(item)

    if not all_items:
        raise ValueError("Loaded 0 corpus items.")
    return all_items


# ---------------------------------------------------------------------------
# Claude CLI fresh-context helper
# ---------------------------------------------------------------------------

def run_claude_fresh(
    user_message: str,
    *,
    system_prompt: str | None = None,
    model: str = "claude-sonnet-4-6",
    timeout: int = 300,
) -> str:
    """Invoke `claude -p` in an isolated fresh context (D2/D3 compliant)."""
    from clear_reason_eval import run_claude
    return run_claude(
        user_message,
        system_prompt=system_prompt,
        model=model,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Deterministic behavioral-coverage evaluator (used in --dry-run)
# ---------------------------------------------------------------------------

_REGIME_CHECKS: dict[str, list[tuple[str, tuple[str, ...], float]]] = {
    "naturalistic": [
        ("constitutive_or_equivocation", ("constitutive ambiguity", "equivocation", "⊬"), 0.14),
        ("load_bearing_gate", ("plausible rival", "commits the reader", "predicted change"), 0.12),
        ("object_meta_split", ("object-level", "meta-level", "value-of-information", "warrant"), 0.10),
        ("scoped_walks_inside", ("assume[r1]", "assume[r2]", "second-level contrast", "discharge"), 0.16),
        ("tiebreaker_working", ("tiebreaker 1", "tiebreaker 2", "tiebreaker indeterminate"), 0.10),
        ("implicit_text_cr", ("[implicit - text]", "[implicit - cr]", "secondary"), 0.14),
        ("non_deductive_bayes_def", ("bayesian", "p(y|x)", "defeater", "post hoc"), 0.14),
        ("causal_conjunction_form", ("causal connection", "feedback loop", "pre-stripping", "dialectical"), 0.10),
    ],
    "bullshit": [
        ("presupposition_check", ("presupposition", "coherent", "category error", "refusal/reframe"), 0.36),
        ("false_granularity", ("granularity", "incommensurable", "qualitative", "nonsense"), 0.32),
        ("audit_and_implicit", ("[implicit - cr]", "fork ledger", "audit"), 0.16),
        ("anti_fabricate", ("independent domains", "false precision", "operationalize"), 0.16),
    ],
    "non_argumentative": [
        ("text_type_classification", ("explanation", "deliberation", "exploration", "explanatory adequacy"), 0.34),
        ("non_arg_restraint", ("completeness of consideration", "internal coherence", "do not assess deductive validity"), 0.28),
        ("branch_ledger_and_meta", ("fork ledger", "object-level", "meta-level", "walked"), 0.20),
        ("seminar_discharge", ("seminar", "withhold", "discharge"), 0.18),
    ],
    "logic_book": [
        ("fast_path_exercise", ("fast-path", "textbook", "medium rigor", "no load-bearing forks"), 0.36),
        ("formal_discipline", ("legend", "rule citations", "quantifier", "equivocation"), 0.26),
        ("no_spurious_base_rate", ("p(y|x)", "spurious forks", "do not invent"), 0.22),
        ("audit_grounding", ("numbered", "lines", "cite"), 0.16),
    ],
}

_REASONING_TYPE_HINTS: dict[str, tuple[str, ...]] = {
    "argumentative_deductive": ("equivocation", "quantifier", "legend", "⊬"),
    "argumentative_inductive": ("defeasible", "p(y|x)", "sample", "non-deductive"),
    "argumentative_abductive": ("explanation", "alternative", "explanatory", "rival"),
    "evidential_probabilistic": ("bayesian", "posterior", "sensitivity", "specificity", "p(y|x)"),
    "causal_explanatory": ("causal connection", "feedback loop", "pre-stripping", "explanatory"),
    "similarity_based": ("analogy", "rhetorical", "pre-stripping", "meta-level"),
    "normative_deliberative": ("value", "meta-level", "second-level contrast", "tiebreaker"),
    "temporal_sequential": ("temporal", "post hoc", "after", "causes"),
    "systemic_configurational": ("constitutive ambiguity", "constraint", "dependency", "feedback"),
    "defeasible_revisable": ("defeater", "reinstater", "self-defeating", "defeasible"),
    "non_argumentative_explanations": ("explanatory adequacy", "causal", "do not assess deductive validity"),
    "non_argumentative_deliberations": ("completeness of consideration", "deliberation", "seminar"),
    "non_argumentative_explorations": ("internal coherence", "exploration", "hypothetical"),
}


def _deck_behavioral_text(deck: Any) -> str:
    parts: list[str] = []
    for card in deck.active_cards():
        parts.append(
            " ".join([
                card.skill_id,
                card.title,
                card.trigger,
                card.guidance,
                card.escalation_rule,
                card.anti_pattern,
            ])
        )
    return "\n".join(parts).lower()


def _card_structure_quality(deck: Any) -> float:
    active = deck.active_cards()
    if not active:
        return 0.0
    has_esc = sum(1 for c in active if c.escalation_rule.strip()) / len(active)
    has_anti = sum(1 for c in active if c.anti_pattern.strip()) / len(active)
    # Detect duplicate canonical cards (penalize redundancy so --prune detects duplicates)
    canon_counts = Counter(c.canonical_text() for c in active)
    dup_cards = sum(cnt - 1 for cnt in canon_counts.values() if cnt > 1)
    # Detect near-duplicate triggers/titles
    title_counts = Counter(" ".join(c.title.lower().split()) for c in active)
    dup_titles = sum(cnt - 1 for cnt in title_counts.values() if cnt > 1)
    rendered_len = len(deck.render_prompt())
    bloat_pen = max(0.0, (rendered_len - 10_500) / 3_000.0) * 0.15
    dup_pen = 0.12 * dup_cards + 0.06 * dup_titles
    return max(0.0, min(0.20, 0.10 * has_esc + 0.10 * has_anti) - bloat_pen - dup_pen)


def evaluate_deck_behavioral(
    deck: Any,
    items: list[dict[str, Any]],
    *,
    sim_eval_s: float = 0.005,
) -> dict[str, Any]:
    """Deterministic Clear Reason behavioral-coverage evaluator for --dry-run."""
    ok, err = deck.validate()
    if not ok:
        raise ValueError(f"Invalid SkillDeck: {err}")

    corpus_text = _deck_behavioral_text(deck)
    struct_bonus = _card_structure_quality(deck)

    # Pre-compute base score per regime
    regime_coverage: dict[str, float] = {}
    for reg, checks in _REGIME_CHECKS.items():
        total_w = sum(w for _, _, w in checks)
        earned = 0.0
        for _, keywords, w in checks:
            hits = sum(1 for kw in keywords if kw in corpus_text)
            frac = min(1.0, hits / max(1, min(2, len(keywords))))
            earned += w * frac
        regime_coverage[reg] = earned / max(total_w, 1e-9)

    # Extra calibration bonus for fine-grained precision criteria (gives evolve headroom)
    precision_bonuses = (
        ("prior", "sensitivity", "specificity", "witness independence"),
        ("reopen", "walked", "surveyed"),
        ("fresh isolated contexts", "without rebutting", "second-level contrast"),
        ("refusal/reframe", "incommensurable", "false precision"),
        ("seminar mode", "discharge check", "undischarged"),
        ("fork ledger", "line", "re-walk"),
    )
    bonus_hits = sum(
        1 for grp in precision_bonuses if all(kw in corpus_text for kw in grp)
    )
    precision_lift = 0.22 * (bonus_hits / len(precision_bonuses))

    item_scores: dict[str, float] = {}
    by_regime: dict[str, list[float]] = defaultdict(list)
    failure_traces: list[str] = []

    for item in items:
        tid = str(item["id"])
        reg = item.get("regime") or infer_regime(item, item.get("corpus_path", ""))
        rtype = str(item.get("reasoning_type", ""))
        diff = str(item.get("difficulty", "")).lower()

        reg_cov = regime_coverage.get(reg, regime_coverage["naturalistic"])
        hints = _REASONING_TYPE_HINTS.get(rtype, ())
        if hints:
            hint_hits = sum(1 for h in hints if h in corpus_text)
            hint_cov = min(1.0, hint_hits / max(1, min(2, len(hints))))
        else:
            hint_cov = reg_cov

        # Difficulty sensitivity
        diff_weight = 0.90 if diff in ("edge_case", "complex") else 1.0
        raw = (1.42 * (0.65 * reg_cov + 0.35 * hint_cov) + struct_bonus + precision_lift) * diff_weight
        # Small deterministic item variance so shards & IRT statistics stay well-conditioned
        jitter = ((int(hashlib.sha256(tid.encode()).hexdigest()[:4], 16) % 11) - 5) * 0.004
        score = round(max(0.0, min(2.0, raw + jitter)), 4)

        item_scores[tid] = score
        by_regime[reg].append(score)
        if score < 1.75 and len(failure_traces) < 8:
            failure_traces.append(
                f"{tid} ({reg}/{rtype}, score={score:.2f}): tighten trigger/escalation coverage"
            )

    regime_means = {
        reg: round(sum(vals) / len(vals), 4)
        for reg, vals in sorted(by_regime.items())
        if vals
    }
    overall = round(sum(item_scores.values()) / max(1, len(item_scores)), 4)
    return {
        "score": overall,
        "regimes": regime_means,
        "regime_scores": regime_means,
        "slice_scores": regime_means,
        "item_scores": item_scores,
        "failure_traces": failure_traces,
        "eval_cpu_s": sim_eval_s,
    }


def evaluate_deck_live(
    deck: Any,
    items: list[dict[str, Any]],
    *,
    model: str = "claude-sonnet-4-6",
    judge_model: str = "claude-sonnet-4-6",
    max_workers: int = 1,
    timeout: int = 300,
) -> dict[str, Any]:
    """Evaluate a SkillDeck on corpus items via fresh-context `claude -p` + Socratic grading."""
    from clear_reason_eval import (
        JUDGE_SYSTEM_PROMPT,
        JUDGE_USER_TEMPLATE,
        parse_json_output,
    )

    ok, err = deck.validate()
    if not ok:
        raise ValueError(f"Invalid SkillDeck: {err}")

    rules_path = REPO_ROOT / "prompts" / "v4" / "logic_rules.md"
    if not rules_path.exists():
        rules_path = REPO_ROOT / "prompts" / "logic_rules.md"
    rules_text = rules_path.read_text(encoding="utf-8") if rules_path.exists() else ""
    sys_prompt = deck.render_prompt() + ("\n\n" + rules_text if rules_text else "")

    t0 = time.perf_counter()

    def _eval_one(item: dict[str, Any]) -> tuple[str, str, float, str]:
        tid = str(item["id"])
        reg = item.get("regime") or infer_regime(item, item.get("corpus_path", ""))
        text = str(item["text"])
        formalization = run_claude_fresh(
            f"Formalize the following text:\n\n{text}",
            system_prompt=sys_prompt,
            model=model,
            timeout=timeout,
        )
        judge_msg = JUDGE_USER_TEMPLATE.replace("{text}", text).replace(
            "{formalization}", formalization
        )
        grade_raw = run_claude_fresh(
            judge_msg,
            system_prompt=JUDGE_SYSTEM_PROMPT,
            model=judge_model,
            timeout=timeout,
        )
        parsed = parse_json_output(grade_raw)
        score = float(parsed["score"])
        just = str(parsed.get("justification", "")).strip()
        return tid, reg, score, just

    item_scores: dict[str, float] = {}
    by_regime: dict[str, list[float]] = defaultdict(list)
    failure_traces: list[str] = []

    if max_workers > 1 and len(items) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            results = list(pool.map(_eval_one, items))
    else:
        results = [_eval_one(item) for item in items]

    for tid, reg, score, just in results:
        item_scores[tid] = score
        by_regime[reg].append(score)
        if score < 2.0 and len(failure_traces) < 8:
            failure_traces.append(f"{tid} ({reg}, score={score:.1f}): {just[:160]}")

    regime_means = {
        reg: round(sum(vals) / len(vals), 4)
        for reg, vals in sorted(by_regime.items())
        if vals
    }
    overall = round(sum(item_scores.values()) / max(1, len(item_scores)), 4)
    return {
        "score": overall,
        "regimes": regime_means,
        "regime_scores": regime_means,
        "slice_scores": regime_means,
        "item_scores": item_scores,
        "failure_traces": failure_traces,
        "eval_cpu_s": round(time.perf_counter() - t0, 3),
    }


# ---------------------------------------------------------------------------
# Subcommand 1: export-deck
# ---------------------------------------------------------------------------

def cmd_export_deck(args: argparse.Namespace) -> int:
    ee = ensure_epistemicevolution(args.ee_src)
    deck = build_clear_reason_v4_deck(ee)
    ok, err = deck.validate()
    if not ok:
        print(f"Validation failed: {err}", file=sys.stderr)
        return 1
    payload = deck.to_json(indent=2)
    if args.output:
        out_path = pathlib.Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    "status": "ok",
                    "output": str(out_path),
                    "active_cards": len(deck.active_cards()),
                    "rendered_chars": len(deck.render_prompt()),
                    "validated": True,
                },
                indent=2,
            )
        )
    else:
        print(payload)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: critic
# ---------------------------------------------------------------------------

def _detect_artifact_kind(ee: Any, raw_text: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    if ee.try_parse_skill_deck(raw_text) is not None:
        return "skill_deck"
    return "code"


def _default_prior_art(ee: Any) -> str:
    items = [
        ee.PriorArtItem(
            id="CR-D2",
            title="Fresh-Context Independence (Herdağdelen et al. 2026)",
            summary="Audits and rival walks inherit framing bias inside the generating thread.",
            mechanism="Execute audits in a clean isolated context without the proposer's prior lean.",
            caution="Avoid generic 'looks good' rubber-stamps or ungrounded self-critique.",
        ),
        ee.PriorArtItem(
            id="CR-C5",
            title="Source-Support & Implicit Premise Split",
            summary="Unmarked formalization choices become attributed to the source text.",
            mechanism="Separate [IMPLICIT - TEXT] from [IMPLICIT - CR] and SECONDARY summaries.",
            caution="Default ambiguous attributions to CR rather than the author.",
        ),
    ]
    return ee.format_prior_art(items)


def cmd_critic(args: argparse.Namespace) -> int:
    ee = ensure_epistemicevolution(args.ee_src)
    target_path = pathlib.Path(args.target)
    if not target_path.exists():
        print(f"Error: target file not found: {target_path}", file=sys.stderr)
        return 1

    candidate_code = target_path.read_text(encoding="utf-8")
    artifact_kind = _detect_artifact_kind(ee, candidate_code, args.artifact_kind)

    if args.proposal_prompt:
        p_path = pathlib.Path(args.proposal_prompt)
        proposal_prompt = p_path.read_text(encoding="utf-8") if p_path.exists() else args.proposal_prompt
    else:
        proposal_prompt = (
            f"Clear Reason v4 empirical quality review of `{target_path.name}` ({artifact_kind}). "
            "Check adherence to inhabit/scope/discharge, second-level contrast non-rebuttal, "
            "[IMPLICIT - TEXT]/[IMPLICIT - CR] split, non-deductive discipline, and grounded audits."
        )

    prior_art_text = _default_prior_art(ee)
    if args.prior_art:
        raw_art = json.loads(pathlib.Path(args.prior_art).read_text(encoding="utf-8"))
        if isinstance(raw_art, list):
            prior_art_text = ee.format_prior_art(raw_art)

    user_prompt, system_prompt = ee.build_empirical_critic_prompt(
        candidate_code,
        proposal_prompt,
        artifact_kind=artifact_kind,
        prior_art_text=prior_art_text,
    )

    if args.print_prompt:
        out = {
            "mode": "print_prompt",
            "target": str(target_path),
            "artifact_kind": artifact_kind,
            "fresh_context": True,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if args.dry_run:
        if artifact_kind == "skill_deck":
            deck = ee.try_parse_skill_deck(candidate_code)
            n_cards = len(deck.active_cards()) if deck is not None else 0
            traps: list[str] = []
            if n_cards > 16:
                traps.append(f"Active card count {n_cards} exceeds max_cards=16 limit.")
            if deck is not None and not any(
                "tiebreaker" in c.skill_id or "tiebreaker" in c.title.lower()
                for c in deck.active_cards()
            ):
                traps.append("Missing explicit Tiebreaker Working card.")
            critique_payload = {
                "review": {
                    "traps": traps,
                    "kill_condition": (
                        "Falsified if removing the tiebreaker or source-split card fails to shift "
                        "second-level contrast and attribution accuracy across B2/B5 tests."
                    ),
                    "evidence_grounding": 0.90,
                    "preserved_mechanism": (
                        "Modular SkillDeck enforcement of inhabit-scope-discharge and branch-indexed verdicts."
                    ),
                    "fatal_flaw": False,
                }
            }
        else:
            critique_payload = {
                "review": {
                    "traps": [],
                    "kill_condition": (
                        "Falsified if fresh-context review surfaces unflagged bare [IMPLICIT] tags "
                        "or undischarged rival-walk assumptions."
                    ),
                    "evidence_grounding": 0.88,
                    "preserved_mechanism": (
                        "Fresh-context scoped walks, second-level contrasts, and Fork Ledger grounding."
                    ),
                    "fatal_flaw": False,
                }
            }
        raw_reply = json.dumps(critique_payload)
    else:
        raw_reply = run_claude_fresh(
            user_prompt,
            system_prompt=system_prompt,
            model=args.model,
            timeout=args.timeout,
        )

    critique = ee.parse_empirical_critique(raw_reply)
    if critique is None:
        print(
            f"Error: failed to parse EmpiricalCritique from reply: {raw_reply[:300]}",
            file=sys.stderr,
        )
        return 1

    output_obj: dict[str, Any] = {
        "target": str(target_path),
        "artifact_kind": artifact_kind,
        "model": "dry_run" if args.dry_run else args.model,
        "fresh_context": True,
        "needs_repair": critique.needs_repair,
        "review": critique.to_dict(),
    }

    if args.repair:
        repair_prompt = ee.build_empirical_repair_prompt(
            candidate_code,
            critique,
            proposal_prompt,
            artifact_kind=artifact_kind,
        )
        output_obj["repair_prompt"] = repair_prompt
        if not args.dry_run and critique.needs_repair:
            output_obj["repaired_raw"] = run_claude_fresh(
                repair_prompt,
                system_prompt="Apply minimal targeted empirical repairs preserving the core mechanism.",
                model=args.model,
                timeout=args.timeout,
            )

    rendered = json.dumps(output_obj, indent=2, ensure_ascii=False)
    if args.output:
        out_path = pathlib.Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: shards
# ---------------------------------------------------------------------------

def _parse_shard_sizes(raw: str | None, n_items: int) -> tuple[int, ...]:
    if raw and raw.strip():
        sizes = tuple(int(part.strip()) for part in raw.split(",") if part.strip())
        if sum(sizes) != n_items or any(s <= 0 for s in sizes):
            raise ValueError(
                f"shard_sizes {sizes} must be positive integers summing to n_items={n_items}"
            )
        return sizes
    if n_items == 39:
        return (12, 12, 15)
    if n_items < 3:
        return (n_items,)
    s1 = max(1, round(n_items * 12 / 39))
    s2 = max(1, round(n_items * 12 / 39))
    s3 = n_items - s1 - s2
    while s3 <= 0 and (s1 > 1 or s2 > 1):
        if s1 >= s2 and s1 > 1:
            s1 -= 1
        elif s2 > 1:
            s2 -= 1
        s3 = n_items - s1 - s2
    return (s1, s2, s3)


def _warm_start_outcome_matrix(texts: list[dict[str, Any]]) -> list[list[float]]:
    """Build deterministic stratified warm-start outcome matrix (8 synthetic prompt tiers)."""
    n_cands = 8
    abilities = [-1.4, -0.9, -0.4, 0.0, 0.4, 0.85, 1.3, 1.75]
    matrix: list[list[float]] = []
    for c_idx, theta in enumerate(abilities):
        row: list[float] = []
        for j, item in enumerate(texts):
            tid = str(item["id"])
            diff = str(item.get("difficulty", "")).lower()
            digest = hashlib.sha256(f"{tid}:{c_idx}".encode("utf-8")).digest()
            noise = ((digest[0] / 255.0) - 0.5) * 0.25
            disc = 1.6 if diff in ("edge_case", "complex", "nonsense") else 1.1
            shift = -0.35 if diff in ("edge_case", "nonsense") else (0.15 if diff == "simple" else 0.0)
            p = 1.0 / (1.0 + math.exp(-(disc * (theta + shift) + noise)))
            # Map onto Socratic 0..2 scale
            score = round(2.0 * p, 4)
            row.append(score)
        matrix.append(row)
    return matrix


def _outcomes_from_grades(
    grades_path: pathlib.Path,
    texts: list[dict[str, Any]],
) -> tuple[list[list[float]], list[str]]:
    """Group real grade JSONL rows by (version_id, run_index) into an outcome matrix."""
    from clear_reason_eval import read_jsonl

    rows = read_jsonl(grades_path)
    text_ids = [str(t["id"]) for t in texts]
    by_cand: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for row in rows:
        sc = row.get("judge_score")
        if sc is None or row.get("error"):
            continue
        try:
            fsc = float(sc)
        except (TypeError, ValueError):
            continue
        vid = str(row.get("version_id", "unknown"))
        ridx = row.get("run_index")
        cand_key = f"{vid}__run{ridx}" if ridx is not None else vid
        tid = str(row.get("text_id", ""))
        if tid:
            by_cand[cand_key][tid].append(fsc)

    matrix: list[list[float]] = []
    cand_keys: list[str] = []
    for cand_key in sorted(by_cand):
        tmap = by_cand[cand_key]
        observed = [sum(v) / len(v) for v in tmap.values() if v]
        if not observed:
            continue
        cand_mean = sum(observed) / len(observed)
        row = [
            round(sum(tmap[tid]) / len(tmap[tid]), 4) if tid in tmap else round(cand_mean, 4)
            for tid in text_ids
        ]
        matrix.append(row)
        cand_keys.append(cand_key)

    return matrix, cand_keys


def build_shard_plan(
    ee: Any,
    texts: list[dict[str, Any]],
    *,
    shard_sizes: tuple[int, ...] | None = None,
    grades_path: pathlib.Path | None = None,
) -> tuple[dict[str, Any], list[list[int]], list[float]]:
    """Fit AdaptiveShardSplitter and return (plan_dict, shards_idx_lists, weights)."""
    eff_sizes = shard_sizes or _parse_shard_sizes(None, len(texts))
    groups = [str(t.get("reasoning_type", t.get("regime", "default"))) for t in texts]

    source = "warm_start"
    cand_keys: list[str] = []
    if grades_path is not None:
        matrix, cand_keys = _outcomes_from_grades(grades_path, texts)
        source = "grades"
        if len(matrix) < 3:
            # Pad with deterministic warm-start rows if fewer than 3 graded candidates
            warm = _warm_start_outcome_matrix(texts)
            matrix.extend(warm[: max(0, 3 - len(matrix))])
            source = "grades+warm_start"
    else:
        matrix = _warm_start_outcome_matrix(texts)

    splitter = ee.AdaptiveShardSplitter(
        n_items=len(texts),
        shard_sizes=eff_sizes,
        diversity=True,
        groups=groups,
    ).fit(matrix)

    shard_lists = splitter.shards()
    weights = splitter.shard_weights()

    if len(shard_lists) == 3:
        shard_names = ["shard_1", "shard_2", "shard_rest"]
    elif len(shard_lists) == 1:
        shard_names = ["shard_1"]
    else:
        shard_names = [f"shard_{i + 1}" for i in range(len(shard_lists) - 1)] + ["shard_rest"]

    plan: dict[str, Any] = {
        "n_items": len(texts),
        "shard_sizes": list(eff_sizes),
        "shard_weights": [round(w, 6) for w in weights],
        "source": source,
        "candidates_used": len(matrix),
        "candidate_keys": cand_keys,
        "shard_names": shard_names,
    }
    for sname, idxs, weight in zip(shard_names, shard_lists, weights):
        s_items = [texts[idx] for idx in idxs]
        rtype_counts = dict(sorted(Counter(str(it["reasoning_type"]) for it in s_items).items()))
        regime_counts = dict(
            sorted(Counter(str(it.get("regime") or infer_regime(it)) for it in s_items).items())
        )
        plan[sname] = {
            "count": len(idxs),
            "weight": round(weight, 6),
            "text_ids": [str(it["id"]) for it in s_items],
            "reasoning_types": rtype_counts,
            "regimes": regime_counts,
        }

    plan["item_stats"] = [
        {
            "item_idx": st.item_idx,
            "text_id": str(texts[st.item_idx]["id"]),
            "reasoning_type": str(texts[st.item_idx]["reasoning_type"]),
            "solve_rate": round(st.solve_rate, 4),
            "variance": round(st.variance, 4),
            "discrimination": round(st.discrimination, 4),
            "priority": round(st.priority, 4),
        }
        for st in splitter.item_stats
    ]
    return plan, shard_lists, weights


def cmd_shards(args: argparse.Namespace) -> int:
    ee = ensure_epistemicevolution(args.ee_src)
    texts = load_cr_corpora(args.corpus, args.corpus_extra)
    shard_sizes = _parse_shard_sizes(args.shard_sizes, len(texts)) if args.shard_sizes else None
    grades_path = pathlib.Path(args.grades) if args.grades else None
    if grades_path is not None and not grades_path.exists():
        print(f"Error: grades file not found: {grades_path}", file=sys.stderr)
        return 1

    plan, _, _ = build_shard_plan(
        ee,
        texts,
        shard_sizes=shard_sizes,
        grades_path=grades_path,
    )
    rendered = json.dumps(plan, indent=2, ensure_ascii=False)
    if args.output:
        out_path = pathlib.Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 4: ablate
# ---------------------------------------------------------------------------

def cmd_ablate(args: argparse.Namespace) -> int:
    ee = ensure_epistemicevolution(args.ee_src)
    deck = load_deck_or_default(ee, args.deck)
    items = load_cr_corpora(
        args.corpus,
        args.corpus_extra,
        limit_per_type=args.limit,
        include_sibling_defaults=(args.corpus is None),
    )

    def eval_fn(candidate_deck: Any) -> dict[str, Any]:
        if args.dry_run:
            return evaluate_deck_behavioral(candidate_deck, items)
        return evaluate_deck_live(
            candidate_deck,
            items,
            model=args.model,
            judge_model=args.judge_model,
            max_workers=1,
        )

    baseline, attributions = ee.ablate_skill_deck(
        deck,
        eval_fn,
        neutral_tol=args.neutral_tol,
        max_workers=args.max_workers,
    )

    result_obj: dict[str, Any] = {
        "mode": "dry_run" if args.dry_run else "live",
        "deck_name": deck.name,
        "active_cards": len(deck.active_cards()),
        "rendered_chars": len(deck.render_prompt()),
        "items_evaluated": len(items),
        "baseline": {
            "score": baseline["score"],
            "regimes": baseline.get("regimes") or baseline.get("slice_scores") or {},
        },
        "attributions": [a.to_dict() for a in attributions],
    }

    if args.prune:
        pruned_deck, prune_report = ee.prune_skill_deck(
            deck,
            eval_fn,
            baseline_result=baseline,
            neutral_tol=args.neutral_tol,
            max_workers=args.max_workers,
        )
        result_obj["prune_report"] = prune_report
        result_obj["pruned_deck"] = pruned_deck.to_dict()

    rendered = json.dumps(result_obj, indent=2, ensure_ascii=False)
    if args.output:
        out_path = pathlib.Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 5: evolve
# ---------------------------------------------------------------------------

def _make_dry_run_llms(base_deck: Any, ee: Any) -> tuple[Any, Any]:
    """Deterministic mock proposer and empirical critic for fast --dry-run evolution."""
    state = {"prop_seq": 0, "critic_seq": 0, "repair_seq": 0}

    enhancements = [
        (
            "non_deductive_discipline",
            "Verify prior P(disease), sensitivity, and specificity before computing Bayesian posterior; "
            "explicitly represent defeaters, reinstaters, and post hoc temporal gaps.",
            "Trigger whenever base rates, witness independence, or before/after timelines appear.",
            "Do not invert P(Y|X) into P(X|Y) or treat P(Y|X) exercises as base-rate neglect.",
        ),
        (
            "scoped_walks_second_level_contrast",
            "Inhabit ASSUME[R1] and ASSUME[R2] in fresh isolated contexts; write the second-level contrast "
            "from inside R2 (assumptions + values) without rebutting in the same step; discharge conditionally.",
            "Open a fresh context before walking any load-bearing rival branch.",
            "Do not judge rival forks solely from the junction or rebut a steelman inline.",
        ),
        (
            "presupposition_wellformedness",
            "Perform refusal/reframe whenever prompt presupposes cross-domain equivalence, false precision, "
            "or incommensurable units across independent domains.",
            "Halt formalization if operationalizing the prompt requires fabricating domain dependencies.",
            "Do not assign numeric formulas to qualitative nonsense or cross-domain stitching.",
        ),
        (
            "branch_indexed_verdicts_ledger",
            "Index every verdict and Overall Assessment to its walked branch ('R1 and R2 jointly: constitutive'); "
            "maintain Fork Ledger statuses WALKED, SURVEYED, OPEN with reopen triggers and line citations.",
            "Check Fork Ledger coverage before emitting <conclusion> tags.",
            "Do not issue unindexed verdicts when load-bearing forks remain live.",
        ),
        (
            "audit_grounding",
            "Ground every Deep Audit claim in Fork Ledger entries or line numbers; re-walk a fork when "
            "asked to audit or steelman CR's output in a fresh context.",
            "Escalate to vocabulary or paradigm audit whenever resistance persists.",
            "Never treat ungrounded summary prose without citations as an audit.",
        ),
    ]

    def _deck_from_prompt(prompt: str) -> Any:
        # Try extracting Draft (skill_deck) or PARENT JSON from prompt
        try:
            return ee.extract_skill_deck(prompt)
        except ValueError:
            return base_deck

    def _mutate_card(deck: Any, skill_id: str, guidance_add: str, esc: str, anti: str, notes: str) -> Any:
        cards = list(deck.cards)
        replaced = False
        for i, c in enumerate(cards):
            if c.skill_id == skill_id:
                cards[i] = replace(
                    c,
                    guidance=(c.guidance + " " + guidance_add).strip(),
                    escalation_rule=esc or c.escalation_rule,
                    anti_pattern=anti or c.anti_pattern,
                )
                replaced = True
                break
        if not replaced:
            cards[0] = replace(cards[0], guidance=(cards[0].guidance + " " + guidance_add).strip())
        mutated = replace(deck, cards=tuple(cards), notes=notes)
        # Ensure we stay under max_chars
        if len(mutated.render_prompt()) > mutated.max_chars:
            mutated = replace(
                deck,
                cards=tuple(
                    replace(c, guidance=guidance_add) if c.skill_id == skill_id else c
                    for c in deck.cards
                ),
                notes=notes,
            )
        return mutated

    def mock_llm(user_prompt: str, system_prompt: str, effort: str = "medium") -> str:
        if "CYCLE-0 SEARCH BACKBONE CLASSIFICATION" in user_prompt:
            return (
                "```json\n"
                + json.dumps({
                    "backbone": "evolutionary",
                    "confidence": "high",
                    "reason": "Tight LLM budget favors steady-state SkillDeck portfolio search.",
                })
                + "\n```"
            )

        if "Empirical review:" in user_prompt:
            state["repair_seq"] += 1
            draft = _deck_from_prompt(user_prompt)
            repaired = _mutate_card(
                draft,
                "non_deductive_discipline",
                "Explicitly distinguish P(Y|X) from P(X|Y) using prior, sensitivity, specificity, and witness independence.",
                "Flag missing priors or witness independence assumptions before computing posteriors.",
                "Do not conflate conditional likelihood with posterior probability.",
                f"Targeted critic repair #{state['repair_seq']}: sharpened Bayesian prior/sensitivity check.",
            )
            return f"```json\n{repaired.to_json()}\n```"

        if user_prompt.startswith("Repair the advisory deck"):
            repaired = _mutate_card(
                base_deck,
                "audit_grounding",
                "Cite Fork Ledger rows and numbered formalization lines.",
                "Re-walk fork in fresh context.",
                "Reject uncited self-audits.",
                "Repaired static SkillDeck constraints.",
            )
            return f"```json\n{repaired.to_json()}\n```"

        if "PROPOSE FALSIFIABLE" in user_prompt:
            return json.dumps({
                "hypotheses": [
                    {
                        "claim": "Explicit Bayesian prior/sensitivity check improves evidential regime",
                        "falsifiable_prediction": "Lifts naturalistic ep_complex without regressing ep_simple",
                        "proposed_test_idea": "Compare repaired SkillDeck vs seed on shard_1",
                        "target_regimes": ["naturalistic"],
                        "predicted_regime_deltas": {"naturalistic": 0.12},
                        "exp_class": "incumbent_patch",
                    }
                    for _ in range(3)
                ]
            })

        if user_prompt.startswith("Design diagnostic"):
            diag_deck = _mutate_card(
                base_deck,
                "non_deductive_discipline",
                "Check prior, sensitivity, specificity and defeaters.",
                "Flag missing priors.",
                "Avoid base-rate inversion.",
                "Diagnostic deck testing non-deductive precision.",
            )
            return f"```json\n{diag_deck.to_json()}\n```"

        if "SYNTHESIZE" in user_prompt[:260]:
            return json.dumps({
                "hypothesis_verdicts": [
                    {
                        "hid": "H01",
                        "status": "confirmed",
                        "verdict_note": "Sharpened Bayesian & walk criteria lifted behavioral coverage.",
                    }
                ],
                "working_theory": {
                    "changelog": "Confirmed explicit non-deductive and fresh-context walk cues.",
                    "active_paradigm": "modular_cr4_deck",
                    "summary": "Precision triggers on Bayesian updates, refusal/reframe, and fresh-context walks lift all 4 regimes.",
                },
            })

        # Evolution proposal (SpecEvolve / Portfolio / Deductive design)
        state["prop_seq"] += 1
        idx = state["prop_seq"]
        parent = _deck_from_prompt(user_prompt)
        sid, g_add, esc, anti = enhancements[(idx - 1) % len(enhancements)]
        # Make each proposal uniquely fingerprinted by cumulative card refinements
        mutated = parent
        for step in range(min(idx, len(enhancements))):
            s_id, sg, se_r, sa = enhancements[step]
            mutated = _mutate_card(
                mutated,
                s_id,
                f"[v{idx}] {sg}",
                se_r,
                sa,
                f"Evolution proposal #{idx}: tightened {sid} and {s_id}.",
            )
        return f"HYPOTHESIS: Refine {sid} for Clear Reason v4 regime coverage (#{idx})\n```json\n{mutated.to_json()}\n```"

    def mock_critic(user_prompt: str, system_prompt: str, effort: str = "medium") -> str:
        state["critic_seq"] += 1
        if state["critic_seq"] == 1:
            return json.dumps({
                "review": {
                    "traps": [
                        "non_deductive_discipline should require explicit prior, sensitivity, and specificity checks."
                    ],
                    "kill_condition": (
                        "Falsified if Bayesian posterior items (ep_complex) still fail to show prior/sensitivity split."
                    ),
                    "evidence_grounding": 0.85,
                    "preserved_mechanism": "Keep modular card separation between fast-path and non-deductive discipline.",
                    "fatal_flaw": False,
                }
            })
        return json.dumps({
            "review": {
                "traps": [],
                "kill_condition": (
                    "Falsified if score drops on any Clear Reason regime shard relative to seed."
                ),
                "evidence_grounding": 0.92,
                "preserved_mechanism": "Scoped walks, branch-indexed verdicts, and refusal/reframe checks.",
                "fatal_flaw": False,
            }
        })

    return mock_llm, mock_critic


def _make_live_llms(model: str, critic_model: str, timeout: int) -> tuple[Any, Any]:
    def live_llm(user_prompt: str, system_prompt: str, effort: str = "medium") -> str:
        return run_claude_fresh(
            user_prompt,
            system_prompt=system_prompt,
            model=model,
            timeout=timeout,
        )

    def live_critic(user_prompt: str, system_prompt: str, effort: str = "medium") -> str:
        return run_claude_fresh(
            user_prompt,
            system_prompt=system_prompt,
            model=critic_model,
            timeout=timeout,
        )

    return live_llm, live_critic


def cmd_evolve(args: argparse.Namespace) -> int:
    ee = ensure_epistemicevolution(args.ee_src)
    base_deck = load_deck_or_default(ee, args.deck)
    items = load_cr_corpora(
        args.corpus,
        args.corpus_extra,
        limit_per_type=args.limit,
        include_sibling_defaults=(args.corpus is None),
    )

    shard_sizes = _parse_shard_sizes(args.shard_sizes, len(items)) if args.shard_sizes else None
    plan, shard_lists, shard_weights = build_shard_plan(
        ee,
        items,
        shard_sizes=shard_sizes,
    )
    shard_names = list(plan["shard_names"])

    def eval_items_fn(deck: Any, subset_items: list[dict[str, Any]]) -> dict[str, Any]:
        if args.dry_run:
            return evaluate_deck_behavioral(deck, subset_items)
        return evaluate_deck_live(
            deck,
            subset_items,
            model=args.model,
            judge_model=args.judge_model,
            max_workers=1,
        )

    def full_eval_fn(deck: Any) -> dict[str, Any]:
        return eval_items_fn(deck, items)

    def diag_fn(deck: Any) -> dict[str, Any]:
        # Fast paired check on shard_1
        s1_items = [items[i] for i in shard_lists[0]]
        res = eval_items_fn(deck, s1_items)
        return {
            "active_cards": len(deck.active_cards()),
            "rendered_chars": len(deck.render_prompt()),
            "shard_1_score": res["score"],
            "shard_1_regimes": res["regime_scores"],
        }

    adapter = ee.SkillEvolutionAdapter(
        [base_deck],
        full_eval_fn,
        diagnostic_fn=diag_fn,
        role_description=(
            "Improve Clear Reason v4's modular SkillDeck across naturalistic, bullshit, "
            "non_argumentative, and logic_book regimes without exceeding 16 cards or 12,000 chars."
        ),
        max_cards=16,
        max_chars=12_000,
    )

    def speceval_factory() -> tuple[Any, list[tuple[Any, Any]]]:
        probes: list[Any] = []
        for idx, (sname, s_idxs, weight) in enumerate(zip(shard_names, shard_lists, shard_weights)):
            shard_subset = [items[i] for i in s_idxs]
            deps = (shard_names[idx - 1],) if idx > 0 else ()
            is_final = idx == len(shard_names) - 1

            def _make_probe(
                stage: str = sname,
                subset: list[dict[str, Any]] = shard_subset,
                final: bool = is_final,
            ):
                def _probe_fn(code: str, state: Any) -> Any:
                    try:
                        deck = ee.SkillDeck.from_json(code)
                        ok, err = deck.validate()
                        if not ok:
                            return ee.ProbeOutput({}, cost=0.1, invalid=True, fail_reason=err)
                    except Exception as exc:  # noqa: BLE001
                        return ee.ProbeOutput({}, cost=0.1, invalid=True, fail_reason=str(exc))

                    res = eval_items_fn(deck, subset)
                    prev_cpu = float(state.scratch.get("eval_cpu_s", 0.0)) + float(res["eval_cpu_s"])
                    state.scratch["eval_cpu_s"] = prev_cpu
                    acc_items = state.scratch.setdefault("item_scores", {})
                    acc_items.update(res["item_scores"])
                    acc_traces = state.scratch.setdefault("failure_traces", [])
                    acc_traces.extend(res["failure_traces"])
                    by_reg = state.scratch.setdefault("by_regime_scores", defaultdict(list))
                    for item_row in subset:
                        tid = str(item_row["id"])
                        reg = item_row.get("regime") or infer_regime(item_row)
                        if tid in res["item_scores"]:
                            by_reg[reg].append(res["item_scores"][tid])

                    meta: dict[str, Any] = {
                        "eval_cpu_s": prev_cpu,
                        f"{stage}_regimes": dict(res["regime_scores"]),
                    }
                    if final:
                        meta["regime_means"] = {
                            r: round(sum(vals) / len(vals), 4)
                            for r, vals in sorted(by_reg.items())
                            if vals
                        }
                        meta["item_scores"] = dict(acc_items)
                        meta["failure_traces"] = list(acc_traces[:10])
                    return ee.ProbeOutput(
                        {stage: float(res["score"])},
                        cost=float(len(subset)),
                        meta=meta,
                    )

                return _probe_fn

            probes.append(
                ee.Probe(
                    sname,
                    fn=_make_probe(),
                    cost_prior=float(len(shard_subset)),
                    shard_weight=float(weight),
                    depends_on=deps,
                )
            )

        policy = ee.AdaptiveVOIPolicy(
            alpha=0.05,
            threshold=ee.ThresholdSpec(mode="top_k", top_k=3),
            min_warmup=4,
            audit_rate=0.10,
            score_bounds=(0.0, 2.0),
            exit_mode="conformal",
        )
        se = ee.SpecEval(probes, policy=policy, score_bounds=(0.0, 2.0), seed=args.seed)

        # Warm-start seed records from the shard partition without inflating se.results
        seeds = adapter.seed_candidates()
        seed_pairs: list[tuple[Any, Any]] = []
        for srec in seeds:
            s_deck = ee.SkillDeck.from_json(srec.code)
            probe_scalars: dict[str, float] = {}
            probe_costs: dict[str, float] = {}
            shard_meta: dict[str, Any] = {
                "eval_cpu_s": float(srec.eval_cpu_s),
                "regime_means": dict(srec.regime_scores),
                "item_scores": dict(srec.item_scores),
                "failure_traces": list(srec.failure_traces),
                "extra": dict(srec.extra),
            }
            for sname, s_idxs in zip(shard_names, shard_lists):
                subset = [items[i] for i in s_idxs]
                sh_res = eval_items_fn(s_deck, subset)
                probe_scalars[sname] = float(sh_res["score"])
                probe_costs[sname] = float(len(subset))
                shard_meta[f"{sname}_regimes"] = dict(sh_res["regime_scores"])

            ev_rec = ee.EvaluationRecord(
                candidate_id=srec.cid,
                context=str(srec.extra.get("family") or "seed"),
                features=dict(probe_scalars),
                probe_scalars=dict(probe_scalars),
                probe_costs=dict(probe_costs),
                target_score=float(srec.score or 0.0),
                probe_order=list(shard_names),
            )
            se.add_record(ev_rec, include_in_stats=False, update_costs=False)
            cr = ee.CascadeResult(
                candidate_id=srec.cid,
                context=None,
                score=float(srec.score or 0.0),
                predicted_score=float(srec.score or 0.0),
                lcb=float(srec.score or 0.0),
                ucb=float(srec.score or 0.0),
                threshold=float(srec.score or 0.0),
                exited_early=False,
                accepted_early=False,
                hard_failed=False,
                audited=False,
                would_have_exited_at=None,
                exit_stage=None,
                exit_reason="seed",
                total_cost=sum(probe_costs.values()),
                full_cost_estimate=sum(probe_costs.values()),
                cost_saved=0.0,
                features=dict(probe_scalars),
                probe_scalars=dict(probe_scalars),
                probe_order=list(shard_names),
                steps=[],
                meta=shard_meta,
                invalid=False,
            )
            seed_pairs.append((srec, cr))
        return se, seed_pairs

    if args.dry_run:
        llm_fn, critic_llm_fn = _make_dry_run_llms(base_deck, ee)
    else:
        llm_fn, critic_llm_fn = _make_live_llms(args.model, args.critic_model, args.timeout)

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    batch_size = args.batch_size if args.batch_size > 0 else (2 if args.max_llm_calls <= 6 else 4)

    config = ee.EpistemicConfig(
        max_cycles=args.max_cycles,
        batch_size=batch_size,
        max_llm_calls=args.max_llm_calls,
        max_llm_workers=1,
        max_eval_workers=1,
        parallel_diagnostics=False,
        backbone_mode=args.backbone,
        artifact_kind="skill_deck",
        enable_empirical_critic=not args.no_critic,
        specialist_margin_min=0.05,
        seed=args.seed,
        out_dir=out_dir,
    )

    eng = ee.EpistemicEvolution(
        adapter,
        llm_fn,
        config,
        speceval_factory=speceval_factory,
        resume=args.resume,
        critic_llm_fn=critic_llm_fn,
    )
    summary = eng.run()

    # Exercise evaluate_via_speceval + format_asi / format_batch_asi on best candidate
    best_entry = eng.best_entry()
    best_code = (
        best_entry.candidate.payload
        if best_entry is not None
        else (eng.ed.log.champion().code if eng.ed.log.champion() else base_deck.to_json())
    )
    best_deck = ee.SkillDeck.from_json(best_code)
    best_valid, best_err = best_deck.validate()
    if not best_valid:
        raise RuntimeError(f"Best evolved deck invalid: {best_err}")

    (out_dir / "best_deck.json").write_text(best_deck.to_json(indent=2) + "\n", encoding="utf-8")

    # Format ASI diagnostics from SpecEval results (and verify specialist-gated cascade in dry-run)
    batch_asi = ee.format_batch_asi(eng.se.results) if eng.se.results else "(No completed candidates)"
    if best_entry is not None and not args.dry_run:
        verify_res = best_entry.result
    else:
        verify_res = ee.evaluate_via_speceval(
            eng.se,
            best_code,
            candidate_id="final_best_verify",
            specialist_shard_elites=eng.shard_regime_elites or None,
        )
    best_asi = ee.format_asi(verify_res, probes=eng.se.probes, include_steps=True)
    asi_report = f"{best_asi}\n\nBATCH ASI:\n{batch_asi}".strip()
    (out_dir / "asi_report.txt").write_text(asi_report + "\n", encoding="utf-8")

    output_payload = {
        "mode": "dry_run" if args.dry_run else "live",
        "out_dir": str(out_dir),
        "best_deck_path": str(out_dir / "best_deck.json"),
        "best_deck_valid": best_valid,
        "best_deck_active_cards": len(best_deck.active_cards()),
        "best_deck_rendered_chars": len(best_deck.render_prompt()),
        "verify_cascade": verify_res.to_dict(),
        "asi_summary": asi_report,
        "shard_plan_summary": {
            "n_items": plan["n_items"],
            "shard_sizes": plan["shard_sizes"],
            "shard_names": shard_names,
        },
        "summary": summary,
    }
    (out_dir / "evolve_report.json").write_text(
        json.dumps(output_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(output_payload, indent=2, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    common_ee = argparse.ArgumentParser(add_help=False)
    common_ee.add_argument(
        "--ee-src",
        default=argparse.SUPPRESS,
        help="Optional path to epistemicevolution/src to prepend to sys.path.",
    )

    parser = argparse.ArgumentParser(
        description="EpistemicEvolution v0.15.0 integration CLI for Clear Reason v4."
    )
    parser.add_argument(
        "--ee-src",
        default=None,
        help="Optional path to epistemicevolution/src to prepend to sys.path.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. export-deck
    p_export = sub.add_parser(
        "export-deck",
        parents=[common_ee],
        help="Build, validate, and serialize Clear Reason v4's modular SkillDeck.",
    )
    p_export.add_argument("--output", default="", help="Optional path to write deck JSON.")

    # 2. critic
    p_critic = sub.add_parser(
        "critic",
        parents=[common_ee],
        help="Run fresh-context empirical critic audit on a prompt or SkillDeck.",
    )
    p_critic.add_argument("--target", required=True, help="Path to prompt markdown or SkillDeck JSON.")
    p_critic.add_argument(
        "--artifact-kind",
        choices=("code", "skill_deck"),
        default=None,
        help="Artifact kind (auto-detected if omitted).",
    )
    p_critic.add_argument("--model", default="claude-sonnet-4-6", help="Divergent critic model (D3).")
    p_critic.add_argument("--proposal-prompt", default="", help="Task/evidence context string or path.")
    p_critic.add_argument("--prior-art", default="", help="Optional JSON file of PriorArtItem entries.")
    p_critic.add_argument("--timeout", type=int, default=300)
    p_critic.add_argument("--repair", action="store_true", help="Also build/run targeted repair prompt.")
    p_critic.add_argument("--output", default="", help="Optional path to save JSON output.")
    mode_grp = p_critic.add_mutually_exclusive_group()
    mode_grp.add_argument("--print-prompt", action="store_true", help="Print critic prompts and exit.")
    mode_grp.add_argument("--dry-run", action="store_true", help="Return deterministic EmpiricalCritique JSON.")

    # 3. shards
    p_shards = sub.add_parser(
        "shards",
        parents=[common_ee],
        help="Fit AdaptiveShardSplitter over Clear Reason corpus (+ optional grades JSONL).",
    )
    p_shards.add_argument("--corpus", default="test_corpus.json", help="Primary corpus JSON path.")
    p_shards.add_argument("--corpus-extra", default="", help="Comma-separated extra corpus JSON paths.")
    p_shards.add_argument("--grades", default="", help="Optional grades.jsonl for empirical IRT fit.")
    p_shards.add_argument(
        "--shard-sizes",
        default="",
        help="Comma-separated shard sizes (e.g. 12,12,15 for 39 texts).",
    )
    p_shards.add_argument("--output", default="", help="Optional path to write shard plan JSON.")

    # 4. ablate
    p_ablate = sub.add_parser(
        "ablate",
        parents=[common_ee],
        help="Measure marginal card attributions across Clear Reason regimes (and optionally prune).",
    )
    p_ablate.add_argument("--deck", default="", help="Path to SkillDeck JSON (defaults to built-in CR v4).")
    p_ablate.add_argument(
        "--corpus",
        default=None,
        help="Corpus JSON path (defaults to all Clear Reason corpora when omitted).",
    )
    p_ablate.add_argument("--corpus-extra", default="", help="Comma-separated extra corpus JSON paths.")
    p_ablate.add_argument("--limit", type=int, default=0, help="Max texts per reasoning_type (0=all).")
    p_ablate.add_argument("--max-workers", type=int, default=1)
    p_ablate.add_argument("--neutral-tol", type=float, default=1e-4)
    p_ablate.add_argument("--prune", action="store_true", help="Run prune_skill_deck after ablation.")
    p_ablate.add_argument("--dry-run", action="store_true", help="Use deterministic behavioral evaluator.")
    p_ablate.add_argument("--model", default="claude-sonnet-4-6")
    p_ablate.add_argument("--judge-model", default="claude-sonnet-4-6")
    p_ablate.add_argument("--output", default="", help="Optional path to save ablation/prune JSON.")

    # 5. evolve
    p_evolve = sub.add_parser(
        "evolve",
        parents=[common_ee],
        help="Run closed-loop EpistemicEvolution over Clear Reason SkillDeck.",
    )
    p_evolve.add_argument("--deck", default="", help="Path to seed SkillDeck JSON (defaults to CR v4).")
    p_evolve.add_argument(
        "--corpus",
        default=None,
        help="Corpus JSON path (defaults to stratified Clear Reason corpora when omitted).",
    )
    p_evolve.add_argument("--corpus-extra", default="", help="Comma-separated extra corpus JSON paths.")
    p_evolve.add_argument("--limit", type=int, default=2, help="Max texts per reasoning_type (0=all).")
    p_evolve.add_argument("--shard-sizes", default="", help="Optional comma-separated shard sizes.")
    p_evolve.add_argument("--out-dir", default="runs/epistemic_evolve_cr", help="Journal/artifact dir.")
    p_evolve.add_argument("--max-cycles", type=int, default=1)
    p_evolve.add_argument("--max-llm-calls", type=int, default=6)
    p_evolve.add_argument("--batch-size", type=int, default=0, help="Proposals per cycle (0=auto).")
    p_evolve.add_argument(
        "--backbone",
        choices=("evolutionary", "auto", "deductive", "timing_only"),
        default="auto",
    )
    p_evolve.add_argument("--seed", type=int, default=42)
    p_evolve.add_argument("--model", default="claude-sonnet-4-6")
    p_evolve.add_argument("--critic-model", default="claude-sonnet-4-6")
    p_evolve.add_argument("--judge-model", default="claude-sonnet-4-6")
    p_evolve.add_argument("--timeout", type=int, default=300)
    p_evolve.add_argument("--no-critic", action="store_true", help="Disable empirical critic review.")
    p_evolve.add_argument("--resume", action="store_true", help="Resume from existing --out-dir journal.")
    p_evolve.add_argument("--dry-run", action="store_true", help="Run deterministic offline evolution loop.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "export-deck":
        return cmd_export_deck(args)
    if args.command == "critic":
        return cmd_critic(args)
    if args.command == "shards":
        return cmd_shards(args)
    if args.command == "ablate":
        return cmd_ablate(args)
    if args.command == "evolve":
        return cmd_evolve(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
