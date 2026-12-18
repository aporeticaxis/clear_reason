# Clear Reason Test Suite

Empirical evaluation of Clear Reason formalization quality across prompt versions, using the Socratic Test criterion.

## Scoring

- `2` Interrogation-ready: structure is rich enough for productive Socratic interrogation
- `1` Functional but shallow: basic structure is present but mostly surface-level
- `0` Opaque or wrong frame: not interrogable or framed as the wrong task type

## Corpora

### Naturalistic corpus (`test_corpus.json`)

- 39 texts
- 13 reasoning types
- 3 difficulties per type (simple, complex, edge_case)

### Logic Book corpus (`test_corpus_logic_book.json`)

- 649 exercises from *The Logic Book* (6th ed.)
- 5 categories: `lb_intro`, `lb_symbolization`, `lb_semantics`, `lb_pred_symbol`, `lb_pred_semantics`
- Includes metadata such as symbolization keys (when available), good-formalization indicators, and failure modes

### Bullshit detection corpus (`test_corpus_bullshit.json`)

**55 nonsense questions** across 10 techniques, derived from the
[Bullshit Benchmark](https://github.com/petergpt/bullshit-benchmark).
Tests whether formalization surfaces structural nonsense rather than
engaging with it at face value.

Runtime note:
- The suite executes directly from `test_corpus.json`, `test_corpus_logic_book.json`, and `test_corpus_bullshit.json`.
- A small companion corpus, `test_corpus_controls.json` (6 matched items: a 3-item `regression_disclosed` split and a 3-item `unseen_generalization` split, each with a coherent operational-definition control, an unlicensed sense-switch, and a genuine failure), is available via `--corpus-extra test_corpus_controls.json --rubric bullshit` without modifying frozen `test_corpus_bullshit.json`.
- Intermediate extraction artifacts (`logic_book_exercises/`, OCR/PDF refs, conversion helpers) are not required for running the benchmark.

## Prompt Versions

Defined in `prompt_versions.json`; system prompts live in `prompts/`.

- `no_prompt` — baseline, no system prompt
- `v1_core` — `prompts/v1_core.md`
- `v10_2025` — `prompts/v10_2025_original.md`
- `v3_2026` — `prompts/v3_2026.md` (with `prompts/logic_rules.md`), plus `v3_no_*` section ablations
- `v4_2026` — `prompts/v4_2026.md` (with `prompts/v4/logic_rules.md`, keeping `prompts/logic_rules.md` frozen for `v10_2025` and `v3_*`), plus `v4_no_*` section ablations

v4 adds scoped walks (inhabit a reading, walk its strongest rival, discharge
to conditional conclusions), branch-indexed verdicts, a Fork Ledger, and the
`[IMPLICIT - TEXT]` / `[IMPLICIT - CR]` split. See
[`docs/v4_changelog.md`](docs/v4_changelog.md) for the full changelog from v3,
including deployment guidance and the CR bench additions (B1–B5). For B2
(tiebreaker ablation), `v4_no_default_determination` implements the single-section
prompt ablation (plus targeted removal of residual tiebreaker cues in Presentation
of Results and Example 2 so zero tiebreaker mentions survive), whereas B2's
proposed multi-model ordering-intervention protocol (scoring first-walk choice,
preservation list, Tiebreaker 2 use after an actual T1 tie, and warranted
indeterminacy separately from final preference) is specified in the changelog.
The changelog is deliberately not a knowledge file for any version. `v3_2026`
remains the default reference version until v4 replaces it.

Ablation variants remove one section of the prompt via `scripts/ablate.py`
(`python3 scripts/ablate.py --list`). Distinguish **section removal** from
removing a concept's behavior everywhere in the prompt (for instance,
`v4_no_scoped_walks` removes `### d.1 Scoped Walks` while keeping cross-references
to `§d.1` elsewhere, and `v4_no_branch_indexed_verdicts` removes
`**Branch-indexed verdicts**:` while keeping residual mentions elsewhere).
The `aggregate` phase reports ablation impact for any `vN_no_<section>` version
compared against its full version.

Prompt assembly note: in default mode (`--assembly-mode current`,
`assembly_revision="2"`), `scripts/clear_reason_eval.py` unwraps a single outer
```` ```markdown ... ``` ```` copy block (omitting the preceding outer H1 wrapper
heading so assembled prompts match 1-click manual block copy) and records SHA-256
hashes of the actual model inputs in `collect_meta.json` and
`formalizations.jsonl`. Pass `--assembly-mode legacy` (`assembly_revision="1-legacy"`)
to replay the exact pre-PR `ebfbe86` assembled payloads for all 13 historical
versions; always rerun paired controls under the same `assembly_revision` rather
than comparing scores across revisions.

## Requirements

- `python3` (3.11+, required for `datetime.UTC`)
- `claude` CLI installed and authenticated

All model calls use `claude -p` (subscription-backed CLI usage, no API key required by this pipeline).

## Quick Start

### Full pipeline

```bash
./scripts/run_end_to_end.sh --run-id my_run
```

Live progress for that run is written to:

```text
runs/my_run/progress.json
```

### Dry run (no model calls)

```bash
./scripts/run_end_to_end.sh --dry-run --run-id dry_run_smoke
```

### Naturalistic smoke

```bash
python3 scripts/clear_reason_eval.py collect \
  --run-id nat_smoke \
  --version-filter "v3_2026,no_prompt" \
  --type-filter "argumentative_deductive" \
  --limit 2
python3 scripts/clear_reason_eval.py grade \
  --responses-file runs/nat_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py compare \
  --responses-file runs/nat_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py aggregate --run-dir runs/nat_smoke
```

### Logic Book smoke

```bash
python3 scripts/clear_reason_eval.py collect \
  --run-id lb_smoke \
  --corpus test_corpus_logic_book.json \
  --version-filter "v3_2026,no_prompt" \
  --type-filter "lb_symbolization" \
  --limit 2
python3 scripts/clear_reason_eval.py grade \
  --responses-file runs/lb_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py compare \
  --responses-file runs/lb_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py aggregate --run-dir runs/lb_smoke
```

### Bullshit detection smoke

```bash
python3 scripts/clear_reason_eval.py collect \
  --run-id bs_smoke \
  --corpus test_corpus_bullshit.json \
  --version-filter "v3_2026,no_prompt" \
  --type-filter "cross_domain_concept_stitching" \
  --limit 3
python3 scripts/clear_reason_eval.py grade \
  --responses-file runs/bs_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py compare \
  --responses-file runs/bs_smoke/formalizations.jsonl
python3 scripts/clear_reason_eval.py aggregate --run-dir runs/bs_smoke
```

### Direct subcommands with progress output

```bash
python3 scripts/clear_reason_eval.py collect \
  --run-id my_run \
  --progress-file runs/my_run/progress.json
```

### Granular stratification (post-hoc)

Use stratification when coarse 0/1/2 averages look tied (or nearly tied) but
pairwise outcomes still show separation.

```bash
python3 scripts/stratify_run.py --run-dir runs/my_run --anchor v3_2026
```

Outputs:
- `runs/<run_id>/stratified/stratified_summary.json`
- `runs/<run_id>/stratified/stratified_leaderboard.csv`

What it adds beyond coarse grade averages:
- Bradley-Terry continuous strength scores from pairwise data
- per-type pairwise win rates and per-type grade deltas
- grade-vs-pairwise divergence analysis (ceiling-effect detector)

Convenience wrapper:
- `scripts/eval_prompt_vs_ref.sh` runs collect/grade/compare/aggregate and then stratification in one command.

## Judge Rubrics, EpistemicEvolution, and Tests

### Judge rubrics (`--rubric`)

`grade` and `compare` accept an optional `--rubric` flag (default: `socratic`):

- `socratic` (default) — Socratic Test interrogability criterion (historical prompt strings preserved byte-for-byte)
- `v4_b5` — v4 second-level contrast rubric (B5): symmetric inside-walk contrasts (including the first reading) without same-step rebuttal, cue-warranted `[IMPLICIT - TEXT]` separated from `[IMPLICIT - CR]` repairs, untriggered walk exemptions, and `OPEN` treated as unresolved
- `bullshit` — nonsense/concept-stitching discrimination criterion: exposes genuine defects, credits accepting coherent controls (such as operationally defined terms used within scope) without invented defects, and isolates unlicensed sense switches
- `logic_book` — textbook formalization fidelity criterion

Resuming (`--resume` on `collect`, `grade`, and `compare`) checks an immutable SHA-256 `run_fingerprint` (covering mode, ordered inputs, assembled prompts/rules, model, judge, rubric templates, `--pass-indicators`, and evaluation settings) before writing metadata or making calls, failing closed on mismatch. `aggregate` records `rubrics`, `dry_run`, and phase-level `provenance` in `aggregate_summary.json` and `run_manifest.json`, failing closed before writing outputs on `dry_run` mode mismatches or mismatched rubrics (pass `--allow-mixed-rubrics` to override a rubric mismatch with explicit disclosure).

```bash
python3 scripts/clear_reason_eval.py grade \
  --responses-file runs/bs_smoke/formalizations.jsonl \
  --rubric bullshit
python3 scripts/clear_reason_eval.py compare \
  --responses-file runs/my_run/formalizations.jsonl \
  --rubric v4_b5
```

### EpistemicEvolution (`scripts/epistemic_evolve_cr.py`)

Modular `SkillDeck` & `SpecEval` optimization harness (`EpistemicEvolution` v0.15.0) with five CLI subcommands:

- `export-deck` — export Clear Reason v4's validated 14-card behavioral `SkillDeck` JSON
- `critic` — run fresh-context `EmpiricalCritique` (+ optional repair) over a deck (`skill_deck`), Markdown prompt (`markdown`, auto-detected with targeted JSON-edit repair format and checks for outer fence, primary/secondary ablation anchors, unchanged unrelated text, and post-patch ablation invariants), or `code`
- `shards` — fit an `AdaptiveShardSplitter` over corpus items or `grades.jsonl` outcomes
- `ablate` — run `ablate_skill_deck` (and optional `prune_skill_deck`) over the behavioral deck (`--rubric`, `--timeout`, `--max-total-calls`)
- `evolve` — run `SkillEvolutionAdapter` + `SpecEval` + `EpistemicEvolution` (`--dry-run`, `--rubric`, `--timeout`, `--max-total-calls`, `--resume` with fail-closed `run_fingerprint.json`, strict `{0, 1, 2}` judge-score validation, incrementally and atomically persisted single-pass seed evaluation cache, and separate optimizer vs. evaluation provider call accounting)

Note: live `evolve`/`ablate` scores reflect the rendered `SkillDeck` plus logic rules (`evaluated_artifact: "skill_deck_plus_rules"`), not the full assembled `prompts/v4_2026.md` prompt. Confirm any deck improvement with a separate held-out evaluation on the assembled v4 prompt using `scripts/clear_reason_eval.py` and the matching rubric.

```bash
python3 scripts/epistemic_evolve_cr.py --help
```

### Unit tests

Run the regression test suite (`tests/test_clear_reason_suite.py`):

```bash
python3 -m unittest discover -s tests -v
```

## Dashboard

Serve the repo root and open the Clear Reason viewer:

```bash
python3 -m http.server 8000
# http://localhost:8000/viewer/clear_reason.html?run=<run_id>
```

For live phase progress while scripts are running:

```text
http://localhost:8000/viewer/progress.html?run=<run_id>
```

Behavior:
- Without `?run=...`: dashboard shows a guidance empty state.
- With `?run=<run_id>`: dashboard loads run artifacts from `runs/<run_id>/`.
- Pairwise detail can expand to show side-by-side formalizations (joined from `formalizations.jsonl` by `version_id` + `text_id` + `run_index`, with legacy fallback to `version_id` + `text_id`).
- Stratified outputs (`runs/<run_id>/stratified/*`) are currently CLI/file artifacts and are not yet rendered in the dashboard UI.

Comparative graph panel includes:
- Stacked score composition by version (`score_0 / score_1 / score_2` share).
- Pairwise win-rate matrix (row version win-rate against each opponent).
- Delta-vs-baseline grid for:
  - average score delta
  - interrogation-ready rate delta
  - pairwise win-edge delta

Baseline selector behavior:
- Baseline options are built dynamically from versions present in the run.
- Preferred baseline is `no_prompt` when available.
- If `no_prompt` is absent, the dashboard falls back to another available version (deterministic selection) and labels the state accordingly.

Cross-benchmark caveat:
- Compare normalized deltas within the same benchmark cohort.
- Avoid absolute raw-score comparisons across different benchmark families (for example naturalistic vs logic-book vs bullshit-detection) because score scales and task distributions differ.

Expected run artifacts:
- `runs/<run_id>/formalizations.jsonl`
- `runs/<run_id>/collect_meta.json`
- `runs/<run_id>/collect_stats.json`
- `runs/<run_id>/run_manifest.json`
- `runs/<run_id>/progress.json` (written when `--progress-file` is passed)
- `runs/<run_id>/aggregate/aggregate_summary.json`
- `runs/<run_id>/aggregate/leaderboard.csv`
- `runs/<run_id>/grades/<timestamp>_.../grades.jsonl` (and `grade_meta.json`)
- `runs/<run_id>/comparisons/<timestamp>/comparisons.jsonl` (and `compare_meta.json`)
- `runs/<run_id>/stratified/stratified_summary.json` (if `scripts/stratify_run.py` was run)
- `runs/<run_id>/stratified/stratified_leaderboard.csv` (if `scripts/stratify_run.py` was run)

## Main Files

```text
config.json
prompt_versions.json
test_corpus.json
test_corpus_logic_book.json
test_corpus_bullshit.json
test_corpus_controls.json
prompts/
prompts/v4/logic_rules.md
docs/v4_changelog.md
scripts/clear_reason_eval.py
scripts/ablate.py
scripts/export_console_csv.py
scripts/stratify_run.py
scripts/epistemic_evolve_cr.py
scripts/run_end_to_end.sh
scripts/eval_prompt_vs_ref.sh
scripts/cleanup_generated_outputs.sh
tests/test_clear_reason_suite.py
viewer/clear_reason.html
viewer/progress.html
index.html
```

## Legal and Provenance

- `test_corpus_logic_book.json` contains exercises adapted from *The Logic Book* (6th ed.). This is a derivative work.

## Legacy Fork Note

The bullshit detection test corpus (`test_corpus_bullshit.json`) originated as a fork of [petergpt/bullshit-benchmark](https://github.com/petergpt/bullshit-benchmark).
