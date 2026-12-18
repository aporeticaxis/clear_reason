#!/usr/bin/env python3
"""Comprehensive regression and integration test suite for Clear Reason v4."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
EE_SRC_FALLBACK = pathlib.Path("/tmp/epistemicevolution/src")

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ablate  # noqa: E402
import clear_reason_eval  # noqa: E402
import epistemic_evolve_cr  # noqa: E402
import stratify_run  # noqa: E402


def _detect_ee() -> tuple[bool, str | None]:
    try:
        import epistemicevolution  # noqa: F401
        return True, None
    except ImportError:
        if (EE_SRC_FALLBACK / "epistemicevolution").is_dir():
            return True, str(EE_SRC_FALLBACK)
        return False, None


HAS_EE, EE_SRC_ARG = _detect_ee()


def _import_ee():
    if EE_SRC_ARG and EE_SRC_ARG not in sys.path:
        sys.path.insert(0, EE_SRC_ARG)
    import epistemicevolution as ee
    return ee


class TestAblationInvariants(unittest.TestCase):
    """Contract 1: ablate.py invariants across v3_2026.md and v4_2026.md."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pv = json.loads((REPO_ROOT / "prompt_versions.json").read_text(encoding="utf-8"))
        cls.v3_path = REPO_ROOT / "prompts" / "v3_2026.md"
        cls.v4_path = REPO_ROOT / "prompts" / "v4_2026.md"
        cls.v3_text = cls.v3_path.read_text(encoding="utf-8")
        cls.v4_text = cls.v4_path.read_text(encoding="utf-8")

    def test_ablation_headers_match_prompt_versions_json(self) -> None:
        self.assertEqual(ablate.ABLATION_HEADERS, self.pv["ablation_headers"])

    def test_every_ablation_entry_in_prompt_versions_runs_cleanly(self) -> None:
        ablation_entries = [
            v for v in self.pv["versions"] if v.get("ablate_section")
        ]
        self.assertGreater(len(ablation_entries), 0)
        for entry in ablation_entries:
            sid = entry["ablate_section"]
            prompt_path = REPO_ROOT / entry["system_prompt_file"]
            orig = prompt_path.read_text(encoding="utf-8")
            with self.subTest(version=entry["id"], section=sid):
                ablated = ablate.get_ablated_prompt(str(prompt_path), sid)
                self.assertTrue(ablated.strip())
                self.assertLess(len(ablated), len(orig))
                self.assertNotIn(ablate.ABLATION_HEADERS[sid], ablated)
                self.assertNotIn("\n\n\n", ablated)

    def test_deep_audit_ablation_preserves_footer_and_audit_grounding(self) -> None:
        v3_out = ablate.get_ablated_prompt(str(self.v3_path), "deep_audit")
        self.assertNotIn("**Deep Audit**", v3_out)
        self.assertIn("Remember:", v3_out)
        self.assertIn(
            'Your role is not to discover the "true logical form" hidden in natural language',
            v3_out,
        )
        self.assertTrue(v3_out.rstrip().endswith("```"))
        self.assertNotIn("\n\n\n", v3_out)

        v4_out = ablate.get_ablated_prompt(str(self.v4_path), "deep_audit")
        self.assertNotIn("**Deep Audit**", v4_out)
        self.assertIn("**Audit Grounding**", v4_out)
        self.assertRegex(v4_out, r"(?:\*\*)?Remember(?:\*\*)?:")
        self.assertIn(
            'Your role is not to discover the "true logical form" hidden in natural language',
            v4_out,
        )
        self.assertTrue(v4_out.rstrip().endswith("```"))
        self.assertNotIn("\n\n\n", v4_out)

    def test_causal_conjunction_ablation_preserves_note_step_on_v3_and_v4(self) -> None:
        for label, path in (("v3", self.v3_path), ("v4", self.v4_path)):
            with self.subTest(prompt=label):
                out = ablate.get_ablated_prompt(str(path), "causal_conjunction")
                self.assertNotIn("**causal connections disguised as conjunctions**", out)
                self.assertIn("Note:", out)
                self.assertIn(
                    "This reconstruction makes explicit the implicit premise",
                    out,
                )
                self.assertNotIn("\n\n\n", out)

    def test_inhabitation_discharge_preserves_divider_in_v4(self) -> None:
        v4_out = ablate.get_ablated_prompt(str(self.v4_path), "inhabitation_discharge")
        self.assertNotIn("**Inhabitation and Discharge**:", v4_out)
        self.assertRegex(v4_out, r"---\s+## Instructions")
        self.assertNotIn("\n\n\n", v4_out)

    def test_pre_stripping_diagnostic_leaves_no_dangling_reference(self) -> None:
        for label, path in (("v3", self.v3_path), ("v4", self.v4_path)):
            with self.subTest(prompt=label):
                out = ablate.get_ablated_prompt(str(path), "pre_stripping_diagnostic")
                self.assertNotIn("**Pre-Stripping Diagnostic**:", out)
                self.assertNotIn("The diagnostic above", out)
                self.assertIn(
                    "Don't confuse rhetorical effectiveness with logical validity",
                    out,
                )
                self.assertNotIn("\n\n\n", out)

    def test_v4_no_default_determination_removes_tiebreaker_working(self) -> None:
        out = ablate.get_ablated_prompt(str(self.v4_path), "default_determination")
        self.assertNotIn("**Default Determination**", out)
        self.assertNotIn("**Tiebreaker working**:", out)
        self.assertNotIn("Tiebreaker working", out)
        self.assertIn("#### Step 1: Survey of Interpretive Choices", out)
        self.assertIn("#### Step 2: First Walk:", out)
        self.assertNotIn("\n\n\n", out)

        v4_no_def = next(
            v for v in self.pv["versions"] if v["id"] == "v4_no_default_determination"
        )
        assembled = clear_reason_eval.assemble_system_prompt(v4_no_def, REPO_ROOT)
        self.assertIsNotNone(assembled)
        self.assertNotIn("Tiebreaker working", assembled)

    def test_blank_lines_collapsed_to_at_most_one(self) -> None:
        synthetic = (
            "## Top\n\n"
            "**Target**:\n"
            "Body line 1.\n\n\n\n"
            "**Next**:\n"
            "Body line 2.\n"
        )
        out = ablate.ablate_section(synthetic, "**Target**:")
        self.assertNotIn("\n\n\n", out)
        self.assertIn("## Top", out)
        self.assertIn("**Next**:", out)

        for sid, header in ablate.ABLATION_HEADERS.items():
            for path in (self.v3_path, self.v4_path):
                text = path.read_text(encoding="utf-8")
                if header not in text:
                    continue
                with self.subTest(file=path.name, section=sid):
                    ablated = ablate.ablate_by_id(text, sid)
                    self.assertNotIn("\n\n\n", ablated)


class TestPromptAndLogicRulesContracts(unittest.TestCase):
    """Contract 2: v4_2026.md, prompts/v4/logic_rules.md, and version hygiene contracts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pv = json.loads((REPO_ROOT / "prompt_versions.json").read_text(encoding="utf-8"))
        cls.v4_text = (REPO_ROOT / "prompts" / "v4_2026.md").read_text(encoding="utf-8")
        cls.v4_rules_text = (REPO_ROOT / "prompts" / "v4" / "logic_rules.md").read_text(
            encoding="utf-8"
        )

    def test_v4_2026_outer_markdown_fence_zero_nested_and_unwrap(self) -> None:
        lines = self.v4_text.splitlines()
        self.assertGreaterEqual(len(lines), 10)
        self.assertEqual(lines[2].strip(), "```markdown")
        self.assertEqual(lines[-1].strip(), "```")
        inner_fences = [
            (idx + 1, ln)
            for idx, ln in enumerate(lines[3:-1], start=3)
            if "```" in ln
        ]
        self.assertEqual(
            inner_fences,
            [],
            f"Nested triple-backtick fences found inside prompts/v4_2026.md: {inner_fences[:5]}",
        )

        for vid in ("v3_2026", "v4_2026"):
            entry = next(v for v in self.pv["versions"] if v["id"] == vid)
            assembled = clear_reason_eval.assemble_system_prompt(entry, REPO_ROOT)
            self.assertIsNotNone(assembled)
            with self.subTest(version=vid):
                self.assertNotIn("```markdown", assembled)
                self.assertNotIn("```\n\n# Logic Rules", assembled)
                self.assertIn("You are 'Clear Reason'", assembled)
                self.assertIn("# Logic Rules", assembled)

    def test_v4_2026_no_bare_implicit_tags(self) -> None:
        self.assertNotIn("[IMPLICIT]", self.v4_text)
        self.assertNotIn("[IMPL]", self.v4_text)
        self.assertIn("[IMPLICIT - TEXT]", self.v4_text)
        self.assertIn("[IMPLICIT - CR]", self.v4_text)

    def test_v4_2026_fixed_examples_and_formal_details(self) -> None:
        self.assertNotIn("K-axiom application", self.v4_text)
        self.assertNotIn("sound throughout", self.v4_text.lower())
        self.assertIsNone(re.search(r"\(H\s*&\s*B\)\s*→\s*E", self.v4_text))
        self.assertIn("(∀x(P(x) → G(x))) →", self.v4_text)

        # Example 2 R2: [IMPLICIT - CR] repair + fundraiser countermodel
        ex2_match = re.search(
            r"#### Step 3: Rival Walk: ASSUME\[R2.*?(?=\n<reasoning>|\n### |\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(ex2_match)
        ex2_r2 = ex2_match.group(0)
        self.assertRegex(
            ex2_r2,
            re.compile(r"(?:Proposed\s+)?[Rr]epair[^\n]*\n.*?\[IMPLICIT\s*-\s*CR\]", re.DOTALL),
        )
        self.assertIn("fundraiser", ex2_r2.lower())
        self.assertRegex(
            ex2_r2,
            re.compile(r"(?:enjoy a fundraiser.*missed|fundraiser.*(?:target|countermodel))", re.IGNORECASE | re.DOTALL),
        )

        # Example 3: R1/R2 walks + [IMPLICIT - CR] bridges 2-6 + Premise 6 (J true, T false) witness
        ex3_match = re.search(
            r"### Example 3:.*?(?=\n## Meta-Cognitive|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(ex3_match)
        ex3_block = ex3_match.group(0)
        self.assertIn("ASSUME[R1", ex3_block)
        self.assertIn("ASSUME[R2", ex3_block)

        recon_match = re.search(
            r"\*\*Detailed Reconstruction\*\*:.*?Derivation:",
            ex3_block,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(recon_match)
        bridge_lines = re.findall(r"^[2-6]\.\s+.*$", recon_match.group(0), flags=re.MULTILINE)
        self.assertEqual(len(bridge_lines), 5)
        for line in bridge_lines:
            self.assertIn("[IMPLICIT - CR]", line)
            self.assertNotIn("[IMPLICIT - TEXT]", line)

        self.assertRegex(
            ex3_block,
            re.compile(
                r"J[^\n]{0,40}\b(?:all be true|true|1)\b[^\n]{0,40}T[^\n]{0,40}\b(?:is false|false|0)\b",
                re.IGNORECASE,
            ),
        )

    def test_v4_2026_wave2_protocol_invariants(self) -> None:
        # Operational-definition negative control on Presupposition Check
        presupp_match = re.search(
            r"\*\*Presupposition & Well-Formedness Check\*\*:.*?(?=\n\*\*Text-Type|\n### |\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(presupp_match)
        presupp_block = presupp_match.group(0)
        self.assertRegex(
            presupp_block,
            re.compile(r"do not reject.*operational(?:ly)?\s+defin", re.IGNORECASE),
        )

        # Symmetric inside-walk second-level contrasts including the first walk
        ambig_match = re.search(
            r"### d\. Handling Ambiguities.*?(?=\n\*\*Default Determination|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(ambig_match)
        self.assertIn("including the first", ambig_match.group(0).lower())

        # Tiebreaker 1 anti-gaming guard ("supplied by a repair") + Tiebreaker 2
        default_det_match = re.search(
            r"\*\*Default Determination\*\*.*?(?=\n\*\*Constitutive|\n### |\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(default_det_match)
        default_det = default_det_match.group(0)
        self.assertIn("supplied by a repair", default_det.lower())
        self.assertIn("Tiebreaker 2", default_det)
        self.assertRegex(
            default_det,
            re.compile(r"Show the working:.*?(?:Tiebreaker\s*2|charit|purpose)", re.DOTALL | re.IGNORECASE),
        )

        # Two-sided Constitutive Ambiguity diagnostic ("try each reading alone")
        const_match = re.search(
            r"\*\*Constitutive Ambiguity Check\*\*:.*?(?=\n\*\*Example|\n### |\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(const_match)
        self.assertIn("try each reading alone", const_match.group(0).lower())

        # Metalevel R1 -> ... scoping vs object-level ->I
        d1_match = re.search(
            r"### d\.1 Scoped Walks.*?(?=\n### |\n---|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(d1_match)
        d1_block = d1_match.group(0)
        self.assertRegex(
            d1_block,
            re.compile(r"\*\*Discharge\.\*\*.*metalevel.*R1\s*→.*→I", re.DOTALL | re.IGNORECASE),
        )

        # Function-vs-attribution [IMPLICIT - TEXT] vs [IMPLICIT - CR] repair split
        f_match = re.search(
            r"### f\. Handling Implicit Context.*?(?=\n### |\n---|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(f_match)
        f_block = f_match.group(0)
        self.assertIn("[IMPLICIT - TEXT]", f_block)
        self.assertIn("attribute", f_block.lower())
        self.assertRegex(f_block, re.compile(r"\[IMPLICIT\s*-\s*CR\].*repair", re.DOTALL | re.IGNORECASE))

        # Seminar Mode alignment
        seminar_match = re.search(
            r"### Seminar Mode.*?(?=\n### |\n---|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(seminar_match)
        seminar_block = seminar_match.group(0)
        self.assertNotIn("present the survey and the second-level contrasts", seminar_block.lower())
        self.assertRegex(
            seminar_block.lower(),
            r"present the survey.*(?:first-level|reserve.*second-level)",
        )

        # C11 Audit Grounding + no-fork fallback
        audit_match = re.search(
            r"\*\*Audit Grounding\*\*.*?(?=\n\*\*Remember|\n---|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(audit_match)
        self.assertIn("If there is no live fork", audit_match.group(0))

    def test_v4_logic_rules_contracts(self) -> None:
        self.assertRegex(self.v4_rules_text, r"\*\*B Axiom\*\*[^\n]*necessary possibility")
        self.assertIn("((P ∨ Q) ∧ (P ∨ R)) → S", self.v4_rules_text)

        # Object-level ->I vs metalevel R1 -> ... scoping
        self.assertIn("object-level", self.v4_rules_text.lower())
        self.assertIn("R1 →", self.v4_rules_text)

        # Substitution of Equivalents classical scope
        self.assertRegex(
            self.v4_rules_text,
            re.compile(r"\*\*Substitution of Equivalents\*\*[^\n]*classical propositional logic", re.IGNORECASE),
        )
        self.assertIn("opaque epistemic", self.v4_rules_text.lower())

        # Quantifiers & restrictions
        self.assertRegex(self.v4_rules_text, r"∃E[^\n]*\[φ\(a\)\s*(?:…|\.\.\.)\s*ψ\]\s*⊢\s*ψ")
        restr_match = re.search(
            r"(?:\*\*)?Restrictions(?:\*\*)?:?.*?(?=\n### |\n---|\Z)",
            self.v4_rules_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(restr_match)
        restr_block = restr_match.group(0)
        self.assertTrue("UG" in restr_block or "∀I" in restr_block)
        self.assertTrue("∃E" in restr_block or "EI" in restr_block)
        self.assertTrue("EG" in restr_block or "∃I" in restr_block)
        self.assertIn("do not export the witness", restr_block.lower())

        # Contradiction introduction & Identity
        self.assertIn("⊥I", self.v4_rules_text)
        self.assertIn("=I", self.v4_rules_text)
        self.assertIn("=E", self.v4_rules_text)

        # Modal Necessitation theorem-only & Systems frame conditions
        self.assertRegex(
            self.v4_rules_text,
            re.compile(r"\*\*Necessitation\*\*[^\n]*theorems only[^\n]*no premise or open assumption", re.IGNORECASE),
        )
        sys_match = re.search(r"\*\*Systems\*\*:[^\n]+", self.v4_rules_text)
        self.assertIsNotNone(sys_match)
        sys_line = sys_match.group(0).lower()
        for prop in ("reflexivity", "transitivity", "symmetry", "euclidean"):
            self.assertIn(prop, sys_line)
        self.assertIn("k + t + 5", sys_line)

        # Fallacy table
        fallacy_lines = {
            name: line
            for line in self.v4_rules_text.splitlines()
            for name in (
                "Affirming the Consequent",
                "Denying the Antecedent",
                "Equivocation",
                "Begging the Question",
                "False Dilemma",
            )
            if name in line
        }
        for invalid_name in ("Affirming the Consequent", "Denying the Antecedent", "Equivocation"):
            self.assertIn(invalid_name, fallacy_lines)
            self.assertIn("⊬", fallacy_lines[invalid_name])
        for valid_name in ("Begging the Question", "False Dilemma"):
            self.assertIn(valid_name, fallacy_lines)
            self.assertIn("formally valid", fallacy_lines[valid_name].lower())

        # Usage Guidelines model/countermodel notes
        usage_match = re.search(r"## Usage Guidelines.*", self.v4_rules_text, flags=re.DOTALL)
        self.assertIsNotNone(usage_match)
        usage = usage_match.group(0)
        self.assertIn("A single confirming model does not establish validity", usage)
        self.assertIn("Name the system. A countermodel must obey its frame conditions.", usage)

    def test_prompt_versions_hygiene_and_all_18_assemble(self) -> None:
        versions = self.pv["versions"]
        self.assertEqual(len(versions), 18)
        v4_entries = [v for v in versions if v["id"].startswith("v4_")]
        non_v4_entries = [v for v in versions if not v["id"].startswith("v4_")]
        self.assertEqual(len(v4_entries), 5)
        self.assertEqual(len(non_v4_entries), 13)

        for v in v4_entries:
            self.assertEqual(v["knowledge_files"], ["prompts/v4/logic_rules.md"])
        allowed_non_v4_kf = ([], ["prompts/logic_rules.md"], ["prompts/logic_rules_v1.md"])
        for v in non_v4_entries:
            self.assertIn(v["knowledge_files"], allowed_non_v4_kf)

        for v in versions:
            with self.subTest(version=v["id"]):
                assembled = clear_reason_eval.assemble_system_prompt(v, REPO_ROOT)
                if v["id"] == "no_prompt":
                    self.assertIsNone(assembled)
                else:
                    self.assertIsInstance(assembled, str)
                    self.assertGreater(len(assembled), 100)
                    self.assertFalse(assembled.lstrip().startswith("```"))

    def test_v3_and_v3_logic_rules_unmodified_vs_head(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git not available")
        probe = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
        )
        if probe.returncode != 0:
            self.skipTest("not inside a git working tree")
        diff = subprocess.run(
            ["git", "diff", "--name-only", "--", "prompts/logic_rules.md", "prompts/v3_2026.md"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(diff.stdout.strip(), "")


class TestCorpusContracts(unittest.TestCase):
    """Contract 3: test_corpus.json counts and ep_simple correction."""

    def test_corpus_structure_and_ep_simple_fix(self) -> None:
        payload = json.loads((REPO_ROOT / "test_corpus.json").read_text(encoding="utf-8"))
        rtypes = payload["reasoning_types"]
        self.assertEqual(len(rtypes), 13)

        texts = [t for rt in rtypes for t in rt["texts"]]
        self.assertEqual(len(texts), 39)
        self.assertEqual(len({t["id"] for t in texts}), 39)
        for rt in rtypes:
            self.assertEqual(len(rt["texts"]), 3, f"Expected 3 texts in {rt['id']}")

        ep_simple = next(t for t in texts if t["id"] == "ep_simple")
        indicators = ep_simple["good_formalization_indicators"].lower()
        self.assertNotIn("requires knowing p(y)", indicators)
        self.assertNotIn("base rate neglect", indicators)
        self.assertNotIn("base-rate neglect", indicators)
        for fm in ep_simple.get("failure_modes", []):
            low = fm.lower()
            self.assertNotIn("missing base rate neglect", low)
            self.assertNotIn("missing base-rate neglect", low)


class TestEvalAndStratifyContracts(unittest.TestCase):
    """Contract 4: clear_reason_eval.py & stratify_run.py contracts."""

    def test_assemble_system_prompt_unwraps_v3_markdown_fence(self) -> None:
        pv = json.loads((REPO_ROOT / "prompt_versions.json").read_text(encoding="utf-8"))
        v3 = next(v for v in pv["versions"] if v["id"] == "v3_2026")
        prompt = clear_reason_eval.assemble_system_prompt(v3, REPO_ROOT)
        self.assertIsNotNone(prompt)
        self.assertFalse(prompt.lstrip().startswith("```markdown"))
        self.assertNotIn("```\n\n# Logic Rules", prompt)
        self.assertIn("You are 'Clear Reason'", prompt)
        self.assertIn("# Logic Rules", prompt)

    def test_run_aggregate_picks_latest_subdirs_and_handles_v3_v4_and_reversed_pairs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = pathlib.Path(tmp) / "run_agg"
            g_old = run_dir / "grades" / "20260101_000000_claude"
            g_new = run_dir / "grades" / "20260202_120000_claude"
            c_old = run_dir / "comparisons" / "20260101_000000"
            c_new = run_dir / "comparisons" / "20260202_120000"
            for d in (g_old, g_new, c_old, c_new):
                d.mkdir(parents=True, exist_ok=True)

            clear_reason_eval.write_jsonl(
                g_old / "grades.jsonl",
                [
                    {
                        "sample_id": "old1",
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "judge_score": 0,
                    }
                ],
            )
            clear_reason_eval.write_jsonl(
                g_new / "grades.jsonl",
                [
                    {
                        "sample_id": "new1",
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "judge_score": 2,
                    },
                    {
                        "sample_id": "new2",
                        "version_id": "v3_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "judge_score": 1,
                    },
                ],
            )

            clear_reason_eval.write_jsonl(
                c_old / "comparisons.jsonl",
                [
                    {
                        "sample_id": "cmp_old",
                        "version_a": "v4_2026",
                        "version_b": "v3_2026",
                        "text_id": "ad_simple",
                        "score": 0,
                    }
                ],
            )
            clear_reason_eval.write_jsonl(
                c_new / "comparisons.jsonl",
                [
                    {
                        "sample_id": "c1",
                        "version_a": "v3_2026",
                        "version_b": "v3_no_default_determination",
                        "text_id": "ad_simple",
                        "score": 1,
                    },
                    {
                        "sample_id": "c2",
                        "version_a": "v3_2026",
                        "version_b": "v3_no_default_determination",
                        "text_id": "ad_complex",
                        "score": 1,
                    },
                    {
                        "sample_id": "c3",
                        "version_a": "v4_2026",
                        "version_b": "v4_no_default_determination",
                        "text_id": "ad_simple",
                        "score": 1,
                    },
                    {
                        "sample_id": "c4",
                        "version_a": "v4_2026",
                        "version_b": "v4_no_default_determination",
                        "text_id": "ad_complex",
                        "score": -1,
                    },
                    {
                        "sample_id": "c5",
                        "version_a": "v4_2026",
                        "version_b": "v4_no_default_determination",
                        "text_id": "ad_edge",
                        "score": -1,
                    },
                    # Reversed pair: ablated is version_a, full v4_2026 is version_b
                    {
                        "sample_id": "c6",
                        "version_a": "v4_no_scoped_walks",
                        "version_b": "v4_2026",
                        "text_id": "ad_simple",
                        "score": -1,
                    },
                    {
                        "sample_id": "c7",
                        "version_a": "v4_no_scoped_walks",
                        "version_b": "v4_2026",
                        "text_id": "ad_complex",
                        "score": -1,
                    },
                    {
                        "sample_id": "c8",
                        "version_a": "v4_no_scoped_walks",
                        "version_b": "v4_2026",
                        "text_id": "ad_edge",
                        "score": 1,
                    },
                ],
            )

            with mock.patch.object(
                sys,
                "argv",
                [
                    "clear_reason_eval.py",
                    "aggregate",
                    "--config",
                    str(REPO_ROOT / "config.json"),
                    "--run-dir",
                    str(run_dir),
                ],
            ):
                args = clear_reason_eval.parse_args()
            rc = clear_reason_eval.run_aggregate(args)
            self.assertEqual(rc, 0)

            manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["grades_dir"], "grades/20260202_120000_claude")
            self.assertEqual(manifest["comparisons_dir"], "comparisons/20260202_120000")

            agg = json.loads(
                (run_dir / "aggregate" / "aggregate_summary.json").read_text(encoding="utf-8")
            )
            lb = {row["version_id"]: row for row in agg["leaderboard"]}
            self.assertEqual(lb["v4_2026"]["avg_score"], 2.0)

            impacts = agg["ablation_impact"]
            v3_def = [
                row for row in impacts
                if row["section"] == "default_determination"
                and "v3_no_default_determination" in (row["version_a"], row["version_b"])
            ]
            v4_def = [
                row for row in impacts
                if row["section"] == "default_determination"
                and "v4_no_default_determination" in (row["version_a"], row["version_b"])
            ]
            self.assertEqual(len(v3_def), 1)
            self.assertEqual(len(v4_def), 1)
            self.assertEqual(v3_def[0]["net_impact"], 2)
            self.assertEqual(v4_def[0]["net_impact"], -1)

            scoped = [row for row in impacts if row["section"] == "scoped_walks"]
            self.assertEqual(len(scoped), 1)
            # Full v4_2026 won 2 of 3 against v4_no_scoped_walks -> +1 net impact
            self.assertEqual(scoped[0]["net_impact"], 1)

    def test_run_compare_preserves_multirun_skips_errors_and_honors_fail_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = pathlib.Path(tmp) / "run_cmp"
            run_dir.mkdir(parents=True, exist_ok=True)
            resp_path = run_dir / "formalizations.jsonl"
            clear_reason_eval.write_jsonl(
                resp_path,
                [
                    {
                        "sample_id": "r1_v4_ad_simple",
                        "run_index": 1,
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded.",
                        "formalization": "Run 1 v4 formalization",
                        "error": "",
                    },
                    {
                        "sample_id": "r1_v3_ad_simple",
                        "run_index": 1,
                        "version_id": "v3_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded.",
                        "formalization": "Run 1 v3 formalization",
                        "error": "",
                    },
                    {
                        "sample_id": "r2_v4_ad_simple",
                        "run_index": 2,
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded.",
                        "formalization": "Run 2 v4 formalization",
                        "error": "",
                    },
                    {
                        "sample_id": "r2_v3_ad_simple",
                        "run_index": 2,
                        "version_id": "v3_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded.",
                        "formalization": "Run 2 v3 formalization",
                        "error": "",
                    },
                    {
                        "sample_id": "r1_v4_err",
                        "run_index": 1,
                        "version_id": "v4_2026",
                        "text_id": "ad_complex",
                        "reasoning_type": "argumentative_deductive",
                        "text": "Complex text",
                        "formalization": "",
                        "error": "upstream timeout",
                    },
                    {
                        "sample_id": "r1_v3_ok",
                        "run_index": 1,
                        "version_id": "v3_2026",
                        "text_id": "ad_complex",
                        "reasoning_type": "argumentative_deductive",
                        "text": "Complex text",
                        "formalization": "Valid v3 formalization",
                        "error": "",
                    },
                ],
            )

            with mock.patch.object(
                sys,
                "argv",
                [
                    "clear_reason_eval.py",
                    "compare",
                    "--config",
                    str(REPO_ROOT / "config.json"),
                    "--responses-file",
                    str(resp_path),
                    "--pair",
                    "v4_2026,v3_2026",
                    "--compare-id",
                    "cmp_dry",
                    "--dry-run",
                    "--no-fail-on-error",
                ],
            ):
                args = clear_reason_eval.parse_args()
            rc = clear_reason_eval.run_compare(args)
            self.assertEqual(rc, 0)

            cmp_rows = clear_reason_eval.read_jsonl(
                run_dir / "comparisons" / "cmp_dry" / "comparisons.jsonl"
            )
            ok_rows = [r for r in cmp_rows if not r.get("error")]
            err_rows = [r for r in cmp_rows if r.get("error")]
            self.assertEqual({r.get("run_index") for r in ok_rows}, {1, 2})
            self.assertEqual(len(ok_rows), 2)
            self.assertEqual(len(err_rows), 1)
            self.assertEqual(err_rows[0]["text_id"], "ad_complex")

            cmp_summary = json.loads(
                (run_dir / "comparisons" / "cmp_dry" / "compare_summary.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(cmp_summary["total_errors"], 1)
            self.assertEqual(cmp_summary["pair_summaries"][0]["total"], 2)

            # Live error path with --fail-on-error -> exit code 2
            with mock.patch.object(
                clear_reason_eval,
                "run_claude",
                side_effect=RuntimeError("simulated judge failure"),
            ):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "clear_reason_eval.py",
                        "compare",
                        "--config",
                        str(REPO_ROOT / "config.json"),
                        "--responses-file",
                        str(resp_path),
                        "--pair",
                        "v4_2026,v3_2026",
                        "--compare-id",
                        "cmp_err",
                        "--fail-on-error",
                    ],
                ):
                    err_args = clear_reason_eval.parse_args()
                err_rc = clear_reason_eval.run_compare(err_args)
                self.assertEqual(err_rc, 2)

    def test_rubric_presets_and_pass_indicators_in_dry_run_grade_and_compare(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = pathlib.Path(tmp) / "run_rubrics"
            run_dir.mkdir(parents=True, exist_ok=True)
            resp_path = run_dir / "formalizations.jsonl"
            clear_reason_eval.write_jsonl(
                resp_path,
                [
                    {
                        "sample_id": "s_v4",
                        "run_index": 1,
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded. Whales are mammals.",
                        "good_formalization_indicators": "Identifies Barbara syllogism and tests validity.",
                        "formalization": "∀x(M(x)→W(x)), M(w) ⊢ W(w)",
                        "error": "",
                    },
                    {
                        "sample_id": "s_v3",
                        "run_index": 1,
                        "version_id": "v3_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "text": "All mammals are warm-blooded. Whales are mammals.",
                        "good_formalization_indicators": "Identifies Barbara syllogism and tests validity.",
                        "formalization": "P → Q, P ⊢ Q",
                        "error": "",
                    },
                ],
            )

            for rubric in ("socratic", "v4_b5", "bullshit", "logic_book"):
                with self.subTest(rubric=rubric):
                    with mock.patch.object(
                        sys,
                        "argv",
                        [
                            "clear_reason_eval.py",
                            "grade",
                            "--config",
                            str(REPO_ROOT / "config.json"),
                            "--responses-file",
                            str(resp_path),
                            "--rubric",
                            rubric,
                            "--pass-indicators",
                            "--grade-id",
                            f"g_{rubric}",
                            "--dry-run",
                        ],
                    ):
                        g_args = clear_reason_eval.parse_args()
                    self.assertEqual(clear_reason_eval.run_grade(g_args), 0)
                    self.assertTrue(
                        (run_dir / "grades" / f"g_{rubric}" / "grades.jsonl").exists()
                    )

                    with mock.patch.object(
                        sys,
                        "argv",
                        [
                            "clear_reason_eval.py",
                            "compare",
                            "--config",
                            str(REPO_ROOT / "config.json"),
                            "--responses-file",
                            str(resp_path),
                            "--pair",
                            "v4_2026,v3_2026",
                            "--rubric",
                            rubric,
                            "--pass-indicators",
                            "--compare-id",
                            f"c_{rubric}",
                            "--dry-run",
                        ],
                    ):
                        c_args = clear_reason_eval.parse_args()
                    self.assertEqual(clear_reason_eval.run_compare(c_args), 0)
                    self.assertTrue(
                        (run_dir / "comparisons" / f"c_{rubric}" / "comparisons.jsonl").exists()
                    )

    def test_stratify_bradley_terry_accumulates_duplicate_pairs_and_none_rendering(self) -> None:
        scores = stratify_run.bradley_terry(
            [
                {"version_a": "A", "version_b": "B", "a_wins": 4, "b_wins": 0, "ties": 0, "total": 4},
                {"version_a": "A", "version_b": "B", "a_wins": 0, "b_wins": 4, "ties": 0, "total": 4},
            ],
            anchor="A",
        )
        self.assertEqual(scores["A"], 1000.0)
        self.assertEqual(scores["B"], 1000.0)

        rev_scores = stratify_run.bradley_terry(
            [
                {"version_a": "A", "version_b": "B", "a_wins": 3, "b_wins": 1, "ties": 0, "total": 4},
                {"version_a": "B", "version_b": "A", "a_wins": 3, "b_wins": 1, "ties": 0, "total": 4},
            ],
            anchor="A",
        )
        self.assertEqual(rev_scores["A"], 1000.0)
        self.assertEqual(rev_scores["B"], 1000.0)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            stratify_run.print_leaderboard(
                [
                    {
                        "rank": 1,
                        "version_id": "v_unscored",
                        "avg_score": None,
                        "bt_strength": None,
                        "pairwise_wins": 0,
                        "pairwise_losses": 0,
                        "pairwise_ties": 0,
                        "pairwise_total": 0,
                        "win_rate": None,
                        "non_loss_rate": None,
                        "win_rate_ci_95": None,
                        "pairwise_edge": 0,
                    }
                ]
            )
        rendered = buf.getvalue()
        self.assertNotIn("0.000", rendered)
        self.assertNotIn("0.0%", rendered)
        self.assertTrue("—" in rendered or "n/a" in rendered.lower())


class TestEpistemicEvolutionCRIntegration(unittest.TestCase):
    """Contract 5: epistemic_evolve_cr.py CLI and epistemicevolution v0.15.0 integration."""

    def test_missing_epistemicevolution_exits_nonzero_with_guidance(self) -> None:
        with mock.patch.dict(sys.modules, {"epistemicevolution": None}):
            with self.assertRaises(SystemExit) as cm:
                epistemic_evolve_cr.ensure_epistemicevolution(None)
        msg = str(cm.exception)
        self.assertIn("pip install", msg)
        self.assertIn("--ee-src", msg)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_export_deck_validates_bounds(self) -> None:
        ee = _import_ee()
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "cr_v4_deck.json"
            argv = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []
            argv += ["export-deck", "--output", str(out_path)]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = epistemic_evolve_cr.main(argv)
            self.assertEqual(rc, 0)
            deck = ee.SkillDeck.from_json(out_path.read_text(encoding="utf-8"))
            self.assertEqual(deck.validate(), (True, ""))
            self.assertEqual(len(deck.active_cards()), 14)
            self.assertLessEqual(len(deck.active_cards()), 16)
            rendered = deck.render_prompt()
            self.assertLessEqual(len(rendered), 12_000)

            low = rendered.lower()
            self.assertIn("operationally defined", low)
            self.assertIn("try each reading alone throughout", low)
            self.assertIn("including r1", low)
            self.assertIn("supplied by a repair", low)
            self.assertIn("r1 →", low)
            self.assertIn("→i", low)
            self.assertIn("proposed repairs", low)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_critic_print_prompt_and_dry_run(self) -> None:
        ee = _import_ee()
        with tempfile.TemporaryDirectory() as tmp:
            deck_path = pathlib.Path(tmp) / "deck.json"
            deck = epistemic_evolve_cr.build_clear_reason_v4_deck(ee)
            deck_path.write_text(deck.to_json(indent=2), encoding="utf-8")

            base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []

            buf_pp = io.StringIO()
            with contextlib.redirect_stdout(buf_pp):
                rc_pp = epistemic_evolve_cr.main(
                    base_flags + ["critic", "--target", str(deck_path), "--print-prompt"]
                )
            self.assertEqual(rc_pp, 0)
            pp_data = json.loads(buf_pp.getvalue())
            self.assertEqual(pp_data["artifact_kind"], "skill_deck")
            self.assertIn("Original task and evidence:", pp_data["user_prompt"])
            self.assertIn("ruthless empirical reviewer", pp_data["system_prompt"])

            buf_dr = io.StringIO()
            with contextlib.redirect_stdout(buf_dr):
                rc_dr = epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "critic",
                        "--target",
                        str(REPO_ROOT / "prompts" / "v4_2026.md"),
                        "--artifact-kind",
                        "code",
                        "--dry-run",
                        "--repair",
                    ]
                )
            self.assertEqual(rc_dr, 0)
            dr_data = json.loads(buf_dr.getvalue())
            critique = ee.parse_empirical_critique(json.dumps({"review": dr_data["review"]}))
            self.assertIsNotNone(critique)
            self.assertIn("repair_prompt", dr_data)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_shards_warm_start_and_grades_fit(self) -> None:
        corpus = json.loads((REPO_ROOT / "test_corpus.json").read_text(encoding="utf-8"))
        all_items = [t for rt in corpus["reasoning_types"] for t in rt["texts"]]
        all_ids = [t["id"] for t in all_items]
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []

        with tempfile.TemporaryDirectory() as tmp:
            out_warm = pathlib.Path(tmp) / "shards_warm.json"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_warm = epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "shards",
                        "--corpus",
                        str(REPO_ROOT / "test_corpus.json"),
                        "--shard-sizes",
                        "12,12,15",
                        "--output",
                        str(out_warm),
                    ]
                )
            self.assertEqual(rc_warm, 0)
            warm_plan = json.loads(out_warm.read_text(encoding="utf-8"))
            self.assertEqual(warm_plan["source"], "warm_start")
            self.assertEqual(
                [warm_plan["shard_1"]["count"], warm_plan["shard_2"]["count"], warm_plan["shard_rest"]["count"]],
                [12, 12, 15],
            )
            combined_ids = (
                warm_plan["shard_1"]["text_ids"]
                + warm_plan["shard_2"]["text_ids"]
                + warm_plan["shard_rest"]["text_ids"]
            )
            self.assertEqual(len(combined_ids), 39)
            self.assertEqual(set(combined_ids), set(all_ids))

            # Fit from synthetic grades.jsonl
            grades_path = pathlib.Path(tmp) / "grades.jsonl"
            grade_rows = []
            for v_idx, vid in enumerate(("no_prompt", "v1_core", "v3_2026", "v4_2026")):
                for t_idx, item in enumerate(all_items):
                    score = min(2, max(0, (v_idx + (t_idx % 2)) // 2))
                    grade_rows.append(
                        {
                            "sample_id": f"{vid}_{item['id']}",
                            "version_id": vid,
                            "run_index": 1,
                            "text_id": item["id"],
                            "judge_score": score,
                            "error": "",
                        }
                    )
            clear_reason_eval.write_jsonl(grades_path, grade_rows)

            buf_gr = io.StringIO()
            with contextlib.redirect_stdout(buf_gr):
                rc_gr = epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "shards",
                        "--corpus",
                        str(REPO_ROOT / "test_corpus.json"),
                        "--grades",
                        str(grades_path),
                        "--shard-sizes",
                        "12,12,15",
                    ]
                )
            self.assertEqual(rc_gr, 0)
            gr_plan = json.loads(buf_gr.getvalue())
            self.assertEqual(gr_plan["source"], "grades")
            self.assertEqual(gr_plan["candidates_used"], 4)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_ablate_dry_run_and_prune(self) -> None:
        ee = _import_ee()
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []

        buf_def = io.StringIO()
        with contextlib.redirect_stdout(buf_def):
            rc = epistemic_evolve_cr.main(
                base_flags + ["ablate", "--dry-run", "--prune", "--max-workers", "1"]
            )
        self.assertEqual(rc, 0)
        res = json.loads(buf_def.getvalue())
        self.assertEqual(
            sorted(res["baseline"]["regimes"].keys()),
            ["bullshit", "logic_book", "naturalistic", "non_argumentative"],
        )
        self.assertEqual(len(res["attributions"]), 14)
        self.assertTrue(
            all(a["classification"] == "beneficial" for a in res["attributions"])
        )
        self.assertFalse(res["prune_report"]["accepted"])

        # Inject a low-value filler card lacking escalation/anti-pattern and verify prune drops it
        with tempfile.TemporaryDirectory() as tmp:
            base_deck = epistemic_evolve_cr.build_clear_reason_v4_deck(ee)
            filler_card = ee.SkillCard(
                skill_id="redundant_filler",
                title="General reminder",
                trigger="Always",
                guidance="Think carefully about the passage.",
                escalation_rule="",
                anti_pattern="",
            )
            bloated = ee.SkillDeck(
                name=base_deck.name,
                role=base_deck.role,
                cards=(*base_deck.cards, filler_card),
            )
            deck_path = pathlib.Path(tmp) / "bloated.json"
            deck_path.write_text(bloated.to_json(indent=2), encoding="utf-8")

            buf_pr = io.StringIO()
            with contextlib.redirect_stdout(buf_pr):
                rc_pr = epistemic_evolve_cr.main(
                    base_flags + ["ablate", "--deck", str(deck_path), "--dry-run", "--prune"]
                )
            self.assertEqual(rc_pr, 0)
            pr_res = json.loads(buf_pr.getvalue())
            self.assertTrue(pr_res["prune_report"]["accepted"])
            self.assertIn("redundant_filler", pr_res["prune_report"]["dropped_skill_ids"])

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_evolve_dry_run_end_to_end(self) -> None:
        ee = _import_ee()
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []
        with tempfile.TemporaryDirectory() as tmp:
            for backbone in ("auto", "evolutionary"):
                out_dir = pathlib.Path(tmp) / f"evo_{backbone}"
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = epistemic_evolve_cr.main(
                        base_flags
                        + [
                            "evolve",
                            "--out-dir",
                            str(out_dir),
                            "--max-cycles",
                            "1",
                            "--max-llm-calls",
                            "6",
                            "--backbone",
                            backbone,
                            "--dry-run",
                        ]
                    )
                self.assertEqual(rc, 0)
                report = json.loads(buf.getvalue())
                self.assertTrue(report["best_deck_valid"])
                self.assertGreater(report["summary"]["best_dev"], 1.5)
                self.assertGreaterEqual(report["summary"]["n_critic_audits"], 1)
                self.assertTrue((out_dir / "epistemic_state.json").exists())
                self.assertTrue((out_dir / "specevolve_journal.jsonl").exists())
                self.assertTrue((out_dir / "summary.json").exists())
                self.assertTrue((out_dir / "best_deck.json").exists())
                self.assertTrue((out_dir / "asi_report.txt").exists())
                best_deck = ee.SkillDeck.from_json((out_dir / "best_deck.json").read_text(encoding="utf-8"))
                self.assertEqual(best_deck.validate(), (True, ""))


class TestViewerAndFiniteChecks(unittest.TestCase):
    """Contract 6: Exhaustive finite checks (modal, FOL, Example 3, SpecEvolve) & dashboard JS."""

    def test_kripke_two_world_modal_256_models(self) -> None:
        worlds = (0, 1)
        all_edges = [(u, v) for u in worlds for v in worlds]
        total_models = 0
        refl_models = 0
        non_t_countermodels = 0
        refl_countermodels = 0
        k_dist_countermodels = 0

        for rel_bits in itertools.product((False, True), repeat=4):
            acc = {w: {v for (u, v), on in zip(all_edges, rel_bits) if on and u == w} for w in worlds}
            is_reflexive = all(w in acc[w] for w in worlds)
            for r_vals in itertools.product((False, True), repeat=2):
                for w_vals in itertools.product((False, True), repeat=2):
                    total_models += 1
                    box_r_imp_w_at_0 = all((not r_vals[u]) or w_vals[u] for u in acc[0])
                    box_r_at_0 = all(r_vals[u] for u in acc[0])
                    box_w_at_0 = all(w_vals[u] for u in acc[0])

                    if box_r_imp_w_at_0 and r_vals[0] and not w_vals[0]:
                        non_t_countermodels += 1
                        if is_reflexive:
                            refl_countermodels += 1
                    if is_reflexive:
                        refl_models += 1
                    if box_r_imp_w_at_0 and box_r_at_0 and not box_w_at_0:
                        k_dist_countermodels += 1

        self.assertEqual(total_models, 256)
        self.assertEqual(refl_models, 64)
        self.assertEqual(non_t_countermodels, 28)
        self.assertEqual(refl_countermodels, 0)
        self.assertEqual(k_dist_countermodels, 0)

    def test_quantifier_scope_2x2_and_3x3(self) -> None:
        # 2x2 exhaustive (16 relations) over D = {False, True}
        d2 = (False, True)
        p2 = [(x, y) for x in d2 for y in d2]
        fwd_2x2 = 0
        rev_2x2_witnesses = []
        for bits in itertools.product((False, True), repeat=4):
            rel = {pair for pair, on in zip(p2, bits) if on}
            eyax = any(all((x, y) in rel for x in d2) for y in d2)
            axey = all(any((x, y) in rel for y in d2) for x in d2)
            if eyax and not axey:
                fwd_2x2 += 1
            if axey and not eyax:
                rev_2x2_witnesses.append(rel)

        self.assertEqual(fwd_2x2, 0)
        self.assertEqual(len(rev_2x2_witnesses), 2)
        self.assertIn({(False, False), (True, True)}, rev_2x2_witnesses)
        self.assertIn({(False, True), (True, False)}, rev_2x2_witnesses)

        # 3x3 exhaustive (512 relations) over D = {0, 1, 2}
        d3 = (0, 1, 2)
        p3 = [(x, y) for x in d3 for y in d3]
        total_3x3 = 0
        fwd_3x3 = 0
        rev_3x3 = 0
        for bits in itertools.product((False, True), repeat=9):
            total_3x3 += 1
            rel = {pair for pair, on in zip(p3, bits) if on}
            eyax = any(all((x, y) in rel for x in d3) for y in d3)
            axey = all(any((x, y) in rel for y in d3) for x in d3)
            if eyax and not axey:
                fwd_3x3 += 1
            if axey and not eyax:
                rev_3x3 += 1

        self.assertEqual(total_3x3, 512)
        self.assertEqual(fwd_3x3, 0)
        self.assertGreater(rev_3x3, 0)
        self.assertEqual(rev_3x3, 174)

        # Scope / conditional distribution witness {(False,False),(True,False),(True,True)}:
        # (∀x P(x) → ∀x Q(x)) holds whereas ∀x(P(x) → Q(x)) fails; also as a 2-world
        # frame on {False, True}, it satisfies K+T+4 while violating B symmetry.
        witness_pairs = {(False, False), (True, False), (True, True)}
        axp_to_axq = (not all(p for p, _ in witness_pairs)) or all(q for _, q in witness_pairs)
        ax_p_to_q = all((not p) or q for p, q in witness_pairs)
        self.assertTrue(axp_to_axq)
        self.assertFalse(ax_p_to_q)

        # Modal B failure check on non-symmetric reflexive-transitive frame witness_pairs
        for (u, v) in witness_pairs:
            if u != v and (v, u) not in witness_pairs:
                found_asym = True
                break
        else:
            found_asym = False
        self.assertTrue(found_asym)

    def test_example3_premise_independence_witnesses(self) -> None:
        all_rows = list(itertools.product((False, True), repeat=6))
        self.assertEqual(len(all_rows), 64)

        def eval_premises(C: bool, H: bool, B: bool, E: bool, J: bool, T: bool) -> list[bool]:
            return [
                C,                             # P1: C
                (not C) or H,                  # P2: C -> H
                (not H) or B,                  # P3: H -> B
                E,                             # P4: E
                (not (H and B and E)) or J,    # P5: (H & B & E) -> J
                (not J) or T,                  # P6: J -> T
            ]

        # Full argument validity: all 6 premises entail T across all 64 assignments
        joint_countermodels = [
            row for row in all_rows if all(eval_premises(*row)) and not row[5]
        ]
        self.assertEqual(joint_countermodels, [])

        # Strict independence of each premise P_i (i in 0..5)
        for omit_idx in range(6):
            witnesses = []
            for row in all_rows:
                vals = eval_premises(*row)
                other_hold = all(v for j, v in enumerate(vals) if j != omit_idx)
                if other_hold and not vals[omit_idx] and not row[5]:
                    witnesses.append(row)
            self.assertGreater(
                len(witnesses),
                0,
                f"Expected independence witness when withholding premise {omit_idx + 1}",
            )
            if omit_idx == 5:
                # Specific witness: C, H, B, E, J = 1, T = 0
                self.assertIn((True, True, True, True, True, False), witnesses)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_specevolve_boolean_projection_example3_chunk2(self) -> None:
        ee = _import_ee()
        full_vars = ("H", "B", "E", "J", "T")
        full_valid = {
            (H, B, E, J, T)
            for H, B, E, J, T in itertools.product((0, 1), repeat=5)
            if E and ((not (H and B and E)) or J) and ((not J) or T)
        }
        self.assertEqual(len(full_valid), 10)

        def eval_cnf(clauses: tuple[tuple[tuple[str, int], ...], ...], row: tuple[int, ...], idx_map: dict[str, int]) -> bool:
            return all(
                any(bool(row[idx_map[var]]) == bool(sign) for var, sign in cl)
                for cl in clauses
            )

        expected_minimal = {
            "HBT": (1, lambda H, B, T: (not (H and B)) or bool(T)),
            "HBET": (2, lambda H, B, E, T: bool(E) and ((not (H and B)) or bool(T))),
            "HBJT": (2, lambda H, B, J, T: ((not (H and B)) or bool(J)) and ((not J) or bool(T))),
            "HBEJT": (
                3,
                lambda H, B, E, J, T: bool(E)
                and ((not (H and B and E)) or bool(J))
                and ((not J) or bool(T)),
            ),
        }

        for vis in ("HBT", "HBET", "HBJT", "HBEJT"):
            idxs = [full_vars.index(v) for v in vis]
            idx_map = {v: i for i, v in enumerate(vis)}
            all_rows = list(itertools.product((0, 1), repeat=len(vis)))
            allowed = {tuple(row[i] for i in idxs) for row in full_valid}
            sub_rows = all_rows[::2]

            def score_clauses(clauses: tuple[tuple[tuple[str, int], ...], ...], rows: list[tuple[int, ...]]) -> tuple[int, float]:
                mismatches = sum(1 for r in rows if eval_cnf(clauses, r, idx_map) != (r in allowed))
                acc = (len(rows) - mismatches) / len(rows)
                if mismatches == 0:
                    acc += 0.25 / (1 + len(clauses)) + 0.05 / (1 + sum(len(c) for c in clauses))
                return mismatches, acc

            probes = [
                ee.Probe(
                    "fast",
                    fn=lambda cl, _st, sr=sub_rows: ee.ProbeOutput({"fast": score_clauses(cl, sr)[1]}, cost=1.0),
                    cost_prior=1.0,
                ),
                ee.Probe(
                    "full",
                    fn=lambda cl, _st, ar=all_rows: ee.ProbeOutput(
                        {"full": score_clauses(cl, ar)[1]},
                        cost=float(len(ar)),
                        meta={"mismatches": score_clauses(cl, ar)[0]},
                    ),
                    cost_prior=float(len(all_rows)),
                    is_target=True,
                ),
            ]
            se = ee.SpecEval(
                probes,
                policy=ee.AdaptiveVOIPolicy(
                    alpha=0.05,
                    threshold=ee.ThresholdSpec(mode="top_k", top_k=2),
                    min_warmup=2,
                    audit_rate=0.25,
                    score_bounds=(0.0, 1.5),
                ),
                score_bounds=(0.0, 1.5),
                seed=0,
            )
            evo = ee.SpecEvolve(se, seeds=[ee.Candidate(())], batch_size=4, max_similarity=None, seed=0)
            rng = random.Random(42)

            def propose(ctx: Any, ar=all_rows, al=allowed, im=idx_map, vs=vis) -> Any:
                base = list(ctx.parents[0].candidate.payload) if ctx.parents else []
                if ctx.role == "crossover" and len(ctx.parents) >= 2:
                    base = list(
                        dict.fromkeys([*ctx.parents[0].candidate.payload, *ctx.parents[1].candidate.payload])
                    )
                fps = [r for r in ar if r not in al and eval_cnf(tuple(base), r, im)]
                fns = [r for r in ar if r in al and not eval_cnf(tuple(base), r, im)]
                nxt = list(base)
                if fns:
                    bad = rng.choice(fns)
                    nxt = [cl for cl in nxt if any(bool(bad[im[v]]) == bool(s) for v, s in cl)]
                elif fps:
                    fp = rng.choice(fps)
                    cand_cl = [(v, 0 if fp[im[v]] else 1) for v in vs]
                    changed = True
                    while changed and len(cand_cl) > 1:
                        changed = False
                        perm = list(cand_cl)
                        rng.shuffle(perm)
                        for lit in perm:
                            shorter = tuple(sorted(c for c in cand_cl if c != lit))
                            if shorter and all(
                                any(bool(r[im[v]]) == bool(s) for v, s in shorter) for r in al
                            ):
                                cand_cl = list(shorter)
                                changed = True
                                break
                    nxt.append(tuple(sorted(cand_cl)))
                elif nxt and rng.random() < 0.5:
                    drop_i = rng.randrange(len(nxt))
                    nxt = nxt[:drop_i] + nxt[drop_i + 1 :]
                elif nxt:
                    i = rng.randrange(len(nxt))
                    if len(nxt[i]) > 1:
                        j = rng.randrange(len(nxt[i]))
                        nxt[i] = tuple(c for k, c in enumerate(nxt[i]) if k != j)
                return ee.Candidate(tuple(sorted(dict.fromkeys(nxt))), hypothesis=f"proj_{vs}")

            res = evo.run(propose, generations=16)
            best_clauses = res.best_candidate.payload
            mismatches, _ = score_clauses(best_clauses, all_rows)
            exp_n_clauses, oracle_fn = expected_minimal[vis]
            with self.subTest(visible=vis):
                self.assertEqual(mismatches, 0)
                self.assertEqual(len(best_clauses), exp_n_clauses)
                for row in all_rows:
                    self.assertEqual(eval_cnf(best_clauses, row, idx_map), oracle_fn(*row))

    def test_viewer_html_script_parses_and_handles_run_index(self) -> None:
        html_path = REPO_ROOT / "viewer" / "clear_reason.html"
        html = html_path.read_text(encoding="utf-8")
        match = re.search(r"<script>\s*(.*?)\s*</script>", html, flags=re.DOTALL)
        self.assertIsNotNone(match, "Expected <script> block in viewer/clear_reason.html")
        js_code = match.group(1)

        self.assertIn("formalizationKeyFor", js_code)
        self.assertIn("item.run_index", js_code)
        self.assertIn("row.run_index", js_code)

        node_bin = shutil.which("node")
        if node_bin:
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as tf:
                tf.write(js_code)
                tf.flush()
                proc = subprocess.run(
                    [node_bin, "--check", tf.name],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, f"node --check failed: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
