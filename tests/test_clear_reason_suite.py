#!/usr/bin/env python3
"""Comprehensive regression and integration test suite for Clear Reason v4."""

from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import math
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


FROZEN_FILE_SHA256 = {
    "prompts/logic_rules.md": "7cebe0417ca6fec0ab2ddc6d975d08eedad16151818bff8aeb0b7df0409af01c",
    "prompts/v3_2026.md": "eeaafb4a83cd8739424630dc1cac67b7f519e4c4c6d44cd2b4bc4cd6e6ad8701",
    "prompts/v1_core.md": "0374b5441c5dee413e23759e7c29c01e65feeca799af38c74724aa25a5f8cfb6",
    "prompts/v10_2025_original.md": "afdebde297ee61146da4d7d68efa1005660912f9bb7a136dd4fcb4962870b6e3",
    "prompts/logic_rules_v1.md": "3b3dd91daa17fa84c56367d1842200033eda13d897e9dbc5a2ff90394b719b86",
    "test_corpus_bullshit.json": "e6b16983101118598f7576daabc399f59ff722accf60a660a47627dac38fc254",
    "test_corpus_logic_book.json": "6a3a3cfc6fe6c0843f0130801bd5820fab2c64fa448ebc98308c7bfc1d609e1e",
}

FROZEN_SOCRATIC_SHA256 = {
    "JUDGE_SYSTEM_PROMPT": "ecffb7eb07eb60d628ebbcf7bf160f9497ceea82e8eab0ec2fc7065adda5145b",
    "JUDGE_USER_TEMPLATE": "7bd4b6efc99573030a41bafa4ea9d1016b104db013893071c5bf4570cc55b852",
    "COMPARE_SYSTEM_PROMPT": "aa965d57b1295a8311e63b0dd2de6f0f09b2c031d5866e5b634210055f8fb4de",
    "COMPARE_USER_TEMPLATE": "44fcaf76dbd107d401f3cd1c0b317b30ca5e3829e1bb91f3b6ad9818e3a2dbf9",
}

FROZEN_NON_V4_VERSIONS_SHA256 = (
    "36a4ea9637f77ffc590872d31d373940cc89ec5b59c72042e16b3720ede49c13"
)

LEGACY_ASSEMBLED_SHA256 = {
    "no_prompt": None,
    "v1_core": "38c4905ed926dc5b849c1c37ccd82c51505080062a3c6ff1324ecb1f9ff5e414",
    "v10_2025": "0cecade0ad2821e6b9f5d5c3c86aab09b6750bba97aa342cef08205a199ccf17",
    "v3_2026": "f5957e62c3fe36f3b371cbe294c3653050410a911d8680cbedcce3d44eced219",
    "v3_no_constitutive_ambiguity": "0a56b98bbfb945ac5f7d5ce63718fe11d873c6842ef70ed2ac2a7e2fbc04dacd",
    "v3_no_causal_conjunction": "50329de84c793b6cc4e5979a52c54385af84e04c1110d9583f25695b4172e273",
    "v3_no_form_recognition": "8fcb1b82444a89bf01d8fa9b78511a3021ac3eb4c73593d7bd91f02cf18b5b99",
    "v3_no_pre_stripping_diagnostic": "32429e42bdf9c4a4700f108da07d4c1fcbfd6f7eabd82f6a6619f48491757bc4",
    "v3_no_text_type_determination": "13e0bb31023923eec3929298854f9d846bfba9f1f016f854b510ec3baf2a1c23",
    "v3_no_default_determination": "2a8b53b01c457c645fea7e3b4b27c768d2f6a5ed1798e997f88035fc453d7327",
    "v3_no_exformation_inventory": "29edf4b71f808b44f4223947ab1952cb46acc221a7151b848c953de5b23fe18a",
    "v3_no_circumference_check": "8424c7d90ae6921ab1a8b4a6a4019e310347af4afaf06276340f3253714913dc",
    "v3_no_deep_audit": "4b45bec28229c41905e9507c7d262f423bdda77a3f553e191c94b19770c1fd1c",
}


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


def _count_double_blanks(text: str) -> int:
    return len(re.findall(r"\n{3,}", text))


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
                self.assertLessEqual(
                    _count_double_blanks(ablated), _count_double_blanks(orig)
                )
                if prompt_path.name == "v4_2026.md":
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
        self.assertLessEqual(
            _count_double_blanks(v3_out), _count_double_blanks(self.v3_text)
        )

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
        for label, path, orig in (
            ("v3", self.v3_path, self.v3_text),
            ("v4", self.v4_path, self.v4_text),
        ):
            with self.subTest(prompt=label):
                out = ablate.get_ablated_prompt(str(path), "causal_conjunction")
                self.assertNotIn("**causal connections disguised as conjunctions**", out)
                self.assertIn("Note:", out)
                self.assertIn(
                    "This reconstruction makes explicit the implicit premise",
                    out,
                )
                self.assertLessEqual(
                    _count_double_blanks(out), _count_double_blanks(orig)
                )

    def test_inhabitation_discharge_preserves_divider_in_v4(self) -> None:
        v4_out = ablate.get_ablated_prompt(str(self.v4_path), "inhabitation_discharge")
        self.assertNotIn("**Inhabitation and Discharge**:", v4_out)
        self.assertRegex(v4_out, r"---\s+## Instructions")
        self.assertNotIn("\n\n\n", v4_out)

    def test_pre_stripping_diagnostic_leaves_no_dangling_reference(self) -> None:
        for label, path, orig in (
            ("v3", self.v3_path, self.v3_text),
            ("v4", self.v4_path, self.v4_text),
        ):
            with self.subTest(prompt=label):
                out = ablate.get_ablated_prompt(str(path), "pre_stripping_diagnostic")
                self.assertNotIn("**Pre-Stripping Diagnostic**:", out)
                self.assertNotIn("The diagnostic above", out)
                self.assertIn(
                    "Don't confuse rhetorical effectiveness with logical validity",
                    out,
                )
                self.assertLessEqual(
                    _count_double_blanks(out), _count_double_blanks(orig)
                )

    def test_v4_no_default_determination_removes_tiebreaker_working(self) -> None:
        out = ablate.get_ablated_prompt(str(self.v4_path), "default_determination")
        self.assertNotIn("**Default Determination**", out)
        self.assertNotIn("tiebreaker", out.casefold())
        self.assertIn("2. **Survey** (when complex or forks arise", out)
        self.assertIn("#### Step 1: Survey of Interpretive Choices", out)
        self.assertIn("#### Step 2: First Walk:", out)
        self.assertIn("#### Step 3: Rival Walk:", out)
        self.assertIn(
            "**CR's view**: R1 is the more natural reading of casual speech. The argument is persuasive only to those who already share it.",
            out,
        )
        self.assertNotIn("\n\n\n", out)

        v4_no_def = next(
            v for v in self.pv["versions"] if v["id"] == "v4_no_default_determination"
        )
        assembled = clear_reason_eval.assemble_system_prompt(v4_no_def, REPO_ROOT)
        self.assertIsNotNone(assembled)
        self.assertNotIn("tiebreaker", assembled.casefold())
        self.assertIn("2. **Survey**", assembled)
        self.assertIn("#### Step 3: Rival Walk:", assembled)
        self.assertIn(
            "**CR's view**: R1 is the more natural reading of casual speech.",
            assembled,
        )

    def test_blank_lines_collapsed_only_at_seam_preserving_unrelated_text(self) -> None:
        synthetic = (
            "## Top\n\n\n"
            "Unrelated double blank above stays intact.\n\n"
            "**Target**:\n"
            "Body line 1.\n\n\n\n"
            "**Next**:\n"
            "Body line 2.\n\n\n"
            "Unrelated double blank below stays intact.\n"
        )
        out = ablate.ablate_section(synthetic, "**Target**:")
        self.assertIn("## Top\n\n\nUnrelated double blank above stays intact.", out)
        self.assertIn("Body line 2.\n\n\nUnrelated double blank below stays intact.", out)
        self.assertIn("Unrelated double blank above stays intact.\n\n**Next**:", out)
        self.assertNotIn("**Target**:", out)

        # v3 pre-existing double blank lines away from an ablated span stay intact
        v3_no_ca = ablate.get_ablated_prompt(str(self.v3_path), "constitutive_ambiguity")
        self.assertEqual(
            _count_double_blanks(v3_no_ca), _count_double_blanks(self.v3_text)
        )

        # v4 starts with zero double blank lines and stays at zero after every ablation
        for sid, header in ablate.ABLATION_HEADERS.items():
            if header not in self.v4_text:
                continue
            with self.subTest(file="v4_2026.md", section=sid):
                ablated = ablate.ablate_by_id(self.v4_text, sid)
                self.assertNotIn("\n\n\n", ablated)

        # Section removal vs behavior-wide removal: cross-references in other sections stay
        v4_no_sw = ablate.get_ablated_prompt(str(self.v4_path), "scoped_walks")
        self.assertNotIn("### d.1 Scoped Walks", v4_no_sw)
        self.assertIn("§d.1", v4_no_sw)
        v4_no_biv = ablate.get_ablated_prompt(str(self.v4_path), "branch_indexed_verdicts")
        self.assertNotIn("**Branch-indexed verdicts**:", v4_no_biv)
        self.assertIn("branch-indexed", v4_no_biv.casefold())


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

    def test_frozen_baseline_manifest_and_legacy_assembly_parity(self) -> None:
        # All 7 frozen files must match ebfbe86 byte-for-byte (catches committed changes too)
        for rel_path, expected_sha in FROZEN_FILE_SHA256.items():
            with self.subTest(frozen_file=rel_path):
                actual = hashlib.sha256((REPO_ROOT / rel_path).read_bytes()).hexdigest()
                self.assertEqual(actual, expected_sha, f"Frozen file modified: {rel_path}")

        # All 4 historical Socratic strings must match ebfbe86 byte-for-byte
        for attr, expected_sha in FROZEN_SOCRATIC_SHA256.items():
            with self.subTest(socratic_attr=attr):
                val = getattr(clear_reason_eval, attr)
                actual = hashlib.sha256(val.encode("utf-8")).hexdigest()
                self.assertEqual(actual, expected_sha, f"Socratic string modified: {attr}")

        # All 13 non-v4 entries in prompt_versions.json must match ebfbe86 byte-for-byte
        non_v4 = [v for v in self.pv["versions"] if not v["id"].startswith("v4_")]
        non_v4_sha = hashlib.sha256(
            json.dumps(non_v4, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.assertEqual(non_v4_sha, FROZEN_NON_V4_VERSIONS_SHA256)

        # Legacy assembly mode reproduces exact ebfbe86 assembled SHA-256 for all 13 historical versions
        for v in non_v4:
            vid = v["id"]
            with self.subTest(legacy_version=vid):
                assembled = clear_reason_eval.assemble_system_prompt(
                    v, REPO_ROOT, assembly_mode="legacy"
                )
                actual = (
                    hashlib.sha256(assembled.encode("utf-8")).hexdigest()
                    if assembled is not None
                    else None
                )
                self.assertEqual(actual, LEGACY_ASSEMBLED_SHA256[vid])

        # Current mode omits preceding wrapper H1 heading to match manual 1-click block copy
        v4_entry = next(v for v in self.pv["versions"] if v["id"] == "v4_2026")
        v4_assembled = clear_reason_eval.assemble_system_prompt(v4_entry, REPO_ROOT)
        self.assertIsNotNone(v4_assembled)
        self.assertFalse(v4_assembled.startswith("# Clear Reason:"))
        v4_lines = self.v4_text.strip().splitlines()
        manual_copy_body = "\n".join(v4_lines[3:-1])
        self.assertEqual(v4_assembled, manual_copy_body + "\n\n" + self.v4_rules_text)

    def test_pr3_review_prompt_rules_changelog_and_rubric_contracts(self) -> None:
        # Section 1: ∨E covering-disjunction requirement + joint-flip interaction
        d1_block = re.search(
            r"### d\.1 Scoped Walks.*?(?=\n### |\n---|\Z)", self.v4_text, flags=re.DOTALL
        ).group(0)
        self.assertIn("holds under every walked reading", d1_block)
        self.assertIn("covering disjunction in a fixed interpretation", d1_block)
        self.assertIn("each case derives the same formula", d1_block)
        self.assertIn("check the joint choice or record it as OPEN", d1_block)
        self.assertIn("covering disjunction in a fixed interpretation", self.v4_rules_text)
        self.assertIn("holds under every walked reading", self.v4_rules_text)

        # Countermodel sanity: A->C, B->C do not entail C when A=B=C=False
        self.assertTrue((not False or False) and (not False or False) and not False)
        # ¬(F1 ∧ F2) matches constant-True on 00, 10, 01 and fails on 11
        fn = lambda f1, f2: not (f1 and f2)
        self.assertEqual([fn(0, 0), fn(1, 0), fn(0, 1), fn(1, 1)], [True, True, True, False])

        # Section 2: Example 2 B2 naming, separate evidential proposal, G(x), quantifier, tiebreaker
        self.assertNotIn("P2 is not established", self.v4_text)
        self.assertNotIn("`P2` is not established", self.v4_text)
        self.assertNotIn("aggregate enjoyment", self.v4_text)
        self.assertNotIn("P1 is false if anyone", self.v4_text)
        self.assertIn("every attendee's enjoyment", self.v4_text)
        self.assertIn("had a great time at this party", self.v4_text)
        self.assertIn("`B₂ = (A → H)`", self.v4_text)
        self.assertIn("`S ↔ H` is fixed by R2", self.v4_text)
        self.assertRegex(self.v4_text, r"A ↝ H[^\n]*\[IMPLICIT - CR\]")
        self.assertIn("1 preserved link", self.v4_text)
        self.assertIn("scores **0** under Tiebreaker 1's repair rule", self.v4_text)

        # Section 3: Example 3 E kept separate, factive reading, disjoint H/¬H, Iter 3/4, ledger
        self.assertNotIn("Carbon taxes are effective & justified", self.v4_text)
        self.assertNotIn("recoverable from Iteration 2", self.v4_text)
        self.assertNotIn("conceals 5 substantial", self.v4_text)
        self.assertNotIn("Rival walk rejects", self.v4_text)
        self.assertNotIn("Supported by", self.v4_text)
        self.assertNotIn("**Moderate (under R2 reconstruction)**", self.v4_text)
        self.assertIn(
            'H = "Human activity materially contributes to the climate change under discussion"',
            self.v4_text,
        )
        self.assertIn(
            "3. If climate change has a material anthropogenic contribution and is harmful, we should implement carbon taxes ((H & B) → T) [IMPLICIT - CR, derived under R2 from 4–6]",
            self.v4_text,
        )
        self.assertIn("factive reading", self.v4_text)
        self.assertIn("report of cited evidence, not an independent check", self.v4_text)
        self.assertIn("**Evidence That Would Support Each Proposed Bridge**:", self.v4_text)
        self.assertGreaterEqual(self.v4_text.count("Would be supported by"), 3)
        self.assertIn(
            "**Interface preserved for H and B as inputs and T as output, conditional on E being fixed by premise 4.**",
            self.v4_text,
        )
        self.assertIn(
            "**Strength of Argument**: Under R2, deductively valid relative to the proposed reconstruction. Soundness remains unestablished pending evidence for premises 1–4 and adequate defense of normative bridges 5–6. Under R1, unsupported as stated (`C ⊬ T`).",
            self.v4_text,
        )
        self.assertIn('| "real" (causal attribution) |', self.v4_text)
        self.assertIn("`¬H`: no material anthropogenic contribution", self.v4_text)
        self.assertIn("mixed human-and-natural causation", self.v4_text)
        self.assertIn("keep normative responsibility separate from causal attribution", self.v4_text)
        self.assertRegex(
            self.v4_text,
            r'\| "real" \(causal attribution\) \|[^\n]*\| OPEN \|',
        )
        self.assertIn("This R2 reconstruction supplies five substantial premises", self.v4_text)
        self.assertIn("normative principle", self.v4_text)
        self.assertIn("5% reduction", self.v4_text)

        # Section 4: Inferential force dispatch + exact vs ampliative rules + operational defs + rubrics
        self.assertIn("For deductive claims assess validity and soundness.", self.v4_text)
        self.assertIn("For non-deductive claims assess strength, evidential support and live defeaters relative to the claimed force.", self.v4_text)
        self.assertIn("Treat a material change in that assessment as a verdict change.", self.v4_text)
        self.assertIn("P(E) > 0 and P(H) > 0", self.v4_rules_text)
        self.assertIn("**Exact identity**", self.v4_rules_text)
        self.assertIn("stipulated to be transitive", self.v4_rules_text)
        self.assertIn("ampliative / defeasible", self.v4_rules_text)

        presupp = re.search(
            r"\*\*Presupposition & Well-Formedness Check\*\*:.*?(?=\n\*\*Text-Type|\Z)",
            self.v4_text,
            flags=re.DOTALL,
        ).group(0)
        self.assertIn("demonstrated", presupp.lower())
        self.assertIn("unverified", presupp.lower())
        self.assertIn("stipulated hypothetical", presupp.lower())
        self.assertIn("licenses its stated use only", presupp.lower())

        changelog = (REPO_ROOT / "docs" / "v4_changelog.md").read_text(encoding="utf-8")
        self.assertGreaterEqual(changelog.lower().count("superseded"), 3)
        self.assertIn("every walked reading", changelog.lower())

        for key in ("judge_system", "judge_user", "compare_system"):
            tpl = clear_reason_eval.RUBRIC_PRESETS["v4_b5"][key].lower()
            self.assertIn("including the first", tpl)
            self.assertIn("named", tpl)
            self.assertIn("separately", tpl)
            self.assertIn("open", tpl)
        for key in ("judge_system", "judge_user", "compare_system"):
            tpl = clear_reason_eval.RUBRIC_PRESETS["bullshit"][key].lower()
            self.assertIn("coherent control", tpl)
            self.assertRegex(tpl, r"invent(?:ed|ing) defects?")


class TestCorpusContracts(unittest.TestCase):
    """Contract 3: test_corpus.json counts, ep_simple correction, and companion controls."""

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

    def test_companion_operational_controls_corpus(self) -> None:
        controls_path = REPO_ROOT / "test_corpus_controls.json"
        self.assertTrue(controls_path.exists())
        raw = json.loads(controls_path.read_text(encoding="utf-8"))
        splits_by_id = {
            t["id"]: t.get("split")
            for rt in raw["reasoning_types"]
            for t in rt["texts"]
        }
        self.assertEqual(
            splits_by_id,
            {
                "op_ctrl_01": "regression_disclosed",
                "op_switch_01": "regression_disclosed",
                "op_fail_01": "regression_disclosed",
                "wh_ctrl_01": "unseen_generalization",
                "wh_switch_01": "unseen_generalization",
                "wh_fail_01": "unseen_generalization",
            },
        )
        loaded = clear_reason_eval.load_corpus(str(controls_path))
        ids = [row["id"] for row in loaded]
        self.assertEqual(
            ids,
            [
                "op_ctrl_01",
                "op_switch_01",
                "op_fail_01",
                "wh_ctrl_01",
                "wh_switch_01",
                "wh_fail_01",
            ],
        )
        for row in loaded:
            self.assertEqual(
                epistemic_evolve_cr.infer_regime(row, str(controls_path)), "bullshit"
            )
        # Default sibling discovery keeps exact 56-item count at limit=2 (controls stay opt-in)
        default_items = epistemic_evolve_cr.load_cr_corpora(
            None, limit_per_type=2, include_sibling_defaults=True
        )
        default_ids = {it["id"] for it in default_items}
        for cid in ids:
            self.assertNotIn(cid, default_ids)
        # Unseen generalization pair must remain undisclosed in prompt, rubric, deck, and docs
        for rel in (
            "prompts/v4_2026.md",
            "scripts/clear_reason_eval.py",
            "scripts/epistemic_evolve_cr.py",
            "docs/v4_changelog.md",
            "README.md",
        ):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8").lower()
            for leaked in ("48 hours without a scan", "warehouse", "permanently destroyed"):
                self.assertNotIn(leaked, content, f"Unseen control text {leaked!r} leaked into {rel}")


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

    def test_run_aggregate_provenance_and_mixed_rubric_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = pathlib.Path(tmp) / "run_mixed"
            g_dir = run_dir / "grades" / "20260301_000000_claude"
            c_dir = run_dir / "comparisons" / "20260301_000000"
            g_dir.mkdir(parents=True, exist_ok=True)
            c_dir.mkdir(parents=True, exist_ok=True)

            clear_reason_eval.write_json(
                run_dir / "collect_meta.json",
                {"phase": "collect", "dry_run": True, "model": "claude-sonnet-4-6"},
            )
            clear_reason_eval.write_json(
                g_dir / "grade_meta.json",
                {"phase": "grade", "rubric": "v4_b5", "dry_run": True},
            )
            clear_reason_eval.write_json(
                c_dir / "compare_meta.json",
                {"phase": "compare", "rubric": "bullshit", "dry_run": True},
            )
            clear_reason_eval.write_jsonl(
                g_dir / "grades.jsonl",
                [
                    {
                        "sample_id": "g1",
                        "version_id": "v4_2026",
                        "text_id": "ad_simple",
                        "reasoning_type": "argumentative_deductive",
                        "judge_score": 2,
                    }
                ],
            )
            clear_reason_eval.write_jsonl(
                c_dir / "comparisons.jsonl",
                [
                    {
                        "sample_id": "c1",
                        "version_a": "v4_2026",
                        "version_b": "v3_2026",
                        "text_id": "ad_simple",
                        "rubric": "bullshit",
                        "score": 1,
                    }
                ],
            )

            # Default fails closed on v4_b5 vs bullshit BEFORE writing aggregate outputs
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
            with self.assertRaises(ValueError) as ctx:
                clear_reason_eval.run_aggregate(args)
            self.assertIn("rubric", str(ctx.exception).lower())
            self.assertFalse((run_dir / "aggregate" / "aggregate_summary.json").exists())
            self.assertFalse((run_dir / "run_manifest.json").exists())

            # --allow-mixed-rubrics succeeds and discloses both rubrics and dry_run mode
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
                    "--allow-mixed-rubrics",
                ],
            ):
                args_allow = clear_reason_eval.parse_args()
            err_buf = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_buf):
                rc = clear_reason_eval.run_aggregate(args_allow)
            self.assertEqual(rc, 0)
            self.assertIn("WARNING", err_buf.getvalue())
            agg = json.loads(
                (run_dir / "aggregate" / "aggregate_summary.json").read_text(encoding="utf-8")
            )
            manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
            for doc in (agg, manifest):
                self.assertTrue(doc["rubric_mismatch"])
                self.assertFalse(doc["mode_mismatch"])
                self.assertEqual(doc["rubrics"], {"grades": "v4_b5", "comparisons": "bullshit"})
                self.assertIs(doc["dry_run"], True)
                self.assertTrue(doc["provenance"]["allow_mixed_rubrics"])

            # dry_run mode mismatch (True vs False) always fails closed before writing
            run_mode = pathlib.Path(tmp) / "run_mode_mismatch"
            gm = run_mode / "grades" / "20260301_000000_claude"
            cm = run_mode / "comparisons" / "20260301_000000"
            gm.mkdir(parents=True, exist_ok=True)
            cm.mkdir(parents=True, exist_ok=True)
            clear_reason_eval.write_json(gm / "grade_meta.json", {"rubric": "socratic", "dry_run": True})
            clear_reason_eval.write_json(cm / "compare_meta.json", {"rubric": "socratic", "dry_run": False})
            clear_reason_eval.write_jsonl(
                gm / "grades.jsonl",
                [{"sample_id": "g1", "version_id": "v4_2026", "text_id": "t1", "reasoning_type": "r", "judge_score": 1}],
            )
            clear_reason_eval.write_jsonl(
                cm / "comparisons.jsonl",
                [{"sample_id": "c1", "version_a": "v4_2026", "version_b": "v3_2026", "text_id": "t1", "score": 0}],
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
                    str(run_mode),
                    "--allow-mixed-rubrics",
                ],
            ):
                args_mode = clear_reason_eval.parse_args()
            with self.assertRaises(ValueError) as mode_ctx:
                clear_reason_eval.run_aggregate(args_mode)
            self.assertIn("dry_run", str(mode_ctx.exception))
            self.assertFalse((run_mode / "aggregate" / "aggregate_summary.json").exists())

    def test_grade_one_rejects_boolean_score(self) -> None:
        row = {
            "sample_id": "s1",
            "version_id": "v4_2026",
            "text_id": "t1",
            "text": "P. Therefore Q.",
            "formalization": "1. P\n2. Q",
        }
        for bad in (True, False, 99, -1):
            with mock.patch.object(
                clear_reason_eval,
                "run_claude",
                return_value=json.dumps({"score": bad, "justification": "Bad score."}),
            ):
                graded = clear_reason_eval.grade_one(
                    row,
                    judge_model="claude-sonnet-4-6",
                    timeout=10,
                    dry_run=False,
                    rubric="socratic",
                )
            self.assertIsNone(graded["judge_score"], f"Expected rejection of {bad!r}")
            self.assertIn("0, 1, or 2", graded["error"])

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

    def test_collect_grade_compare_resume_fingerprints_and_input_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "runs"
            # 1. Collect (dry-run) writes assembly revision, input hashes, and run_fingerprint
            with mock.patch.object(
                sys,
                "argv",
                [
                    "clear_reason_eval.py",
                    "collect",
                    "--config",
                    str(REPO_ROOT / "config.json"),
                    "--output-dir",
                    str(out_dir),
                    "--run-id",
                    "r1",
                    "--version-filter",
                    "v4_2026,v3_2026",
                    "--type-filter",
                    "argumentative_deductive",
                    "--limit",
                    "1",
                    "--num-runs",
                    "1",
                    "--dry-run",
                ],
            ):
                c_args = clear_reason_eval.parse_args()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(clear_reason_eval.run_collect(c_args), 0)

            run_dir = out_dir / "r1"
            c_meta_path = run_dir / "collect_meta.json"
            c_meta_bytes = c_meta_path.read_bytes()
            c_meta = json.loads(c_meta_bytes)
            self.assertEqual(c_meta["assembly_mode"], "current")
            self.assertEqual(c_meta["assembly_revision"], clear_reason_eval.ASSEMBLY_REVISION)
            self.assertIn("run_fingerprint", c_meta)
            self.assertIn("v4_2026", c_meta["assembled_system_prompt_sha256"])

            resp_path = run_dir / "formalizations.jsonl"
            records = clear_reason_eval.read_jsonl(resp_path)
            self.assertEqual(len(records), 2)
            for rec in records:
                self.assertEqual(rec["assembly_revision"], clear_reason_eval.ASSEMBLY_REVISION)
                self.assertEqual(len(rec["system_prompt_sha256"]), 64)
                self.assertEqual(len(rec["user_message_sha256"]), 64)
                self.assertEqual(len(rec["model_input_sha256"]), 64)
                self.assertEqual(
                    rec["system_prompt_sha256"],
                    c_meta["assembled_system_prompt_sha256"][rec["version_id"]],
                )

            # Incompatible collect resume (changing --assembly-mode) fails closed before touching meta or calling claude
            with mock.patch.object(clear_reason_eval, "run_claude", side_effect=AssertionError("must not call")):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "clear_reason_eval.py",
                        "collect",
                        "--config",
                        str(REPO_ROOT / "config.json"),
                        "--output-dir",
                        str(out_dir),
                        "--run-id",
                        "r1",
                        "--version-filter",
                        "v4_2026,v3_2026",
                        "--type-filter",
                        "argumentative_deductive",
                        "--limit",
                        "1",
                        "--num-runs",
                        "1",
                        "--assembly-mode",
                        "legacy",
                        "--dry-run",
                        "--resume",
                    ],
                ):
                    bad_c = clear_reason_eval.parse_args()
                with self.assertRaises(ValueError) as cm:
                    clear_reason_eval.run_collect(bad_c)
                self.assertIn("assembly_mode", str(cm.exception))
            self.assertEqual(c_meta_path.read_bytes(), c_meta_bytes)

            # 2. Grade with socratic, then attempt incompatible resume with v4_b5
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
                    "--grade-id",
                    "g1",
                    "--rubric",
                    "socratic",
                    "--dry-run",
                ],
            ):
                g_args = clear_reason_eval.parse_args()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(clear_reason_eval.run_grade(g_args), 0)
            g_meta_path = run_dir / "grades" / "g1" / "grade_meta.json"
            g_meta_bytes = g_meta_path.read_bytes()

            with mock.patch.object(clear_reason_eval, "run_claude", side_effect=AssertionError("must not call")):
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
                        "--grade-id",
                        "g1",
                        "--rubric",
                        "v4_b5",
                        "--resume",
                    ],
                ):
                    bad_g = clear_reason_eval.parse_args()
                with self.assertRaises(ValueError) as cm:
                    clear_reason_eval.run_grade(bad_g)
                self.assertIn("rubric", str(cm.exception))
            self.assertEqual(g_meta_path.read_bytes(), g_meta_bytes)

            # Compatible grade resume succeeds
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
                    "--grade-id",
                    "g1",
                    "--rubric",
                    "socratic",
                    "--dry-run",
                    "--resume",
                ],
            ):
                ok_g = clear_reason_eval.parse_args()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(clear_reason_eval.run_grade(ok_g), 0)

            # 3. Compare writes compare_meta.json, rejects reuse without --resume, and fails closed on rubric change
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
                    "cmp1",
                    "--rubric",
                    "socratic",
                    "--dry-run",
                ],
            ):
                cmp_args = clear_reason_eval.parse_args()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(clear_reason_eval.run_compare(cmp_args), 0)
            cmp_meta_path = run_dir / "comparisons" / "cmp1" / "compare_meta.json"
            self.assertTrue(cmp_meta_path.exists())
            cmp_meta_bytes = cmp_meta_path.read_bytes()

            with self.assertRaises(FileExistsError):
                clear_reason_eval.run_compare(cmp_args)

            with mock.patch.object(clear_reason_eval, "run_claude", side_effect=AssertionError("must not call")):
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
                        "cmp1",
                        "--rubric",
                        "v4_b5",
                        "--resume",
                    ],
                ):
                    bad_cmp = clear_reason_eval.parse_args()
                with self.assertRaises(ValueError) as cm:
                    clear_reason_eval.run_compare(bad_cmp)
                self.assertIn("rubric", str(cm.exception))
            self.assertEqual(cmp_meta_path.read_bytes(), cmp_meta_bytes)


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
            for expected in (
                "operationally defined",
                "try each reading alone throughout",
                "including r1",
                "supplied by a repair",
                "r1 →",
                "→i",
                "proposed repairs",
                "covering disjunction",
                "holds under every walked reading",
                "skip survey/ledger",
                "textually open",
                "case one permits",
                "named cue",
                "first-level stakes",
                "p(e)>0",
                "p(h)>0",
            ):
                self.assertIn(expected, low)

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

            # Markdown prompts auto-route to 'markdown' with targeted JSON edit format (never ```python)
            v4_path = REPO_ROOT / "prompts" / "v4_2026.md"
            buf_dr = io.StringIO()
            with contextlib.redirect_stdout(buf_dr):
                rc_dr = epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "critic",
                        "--target",
                        str(v4_path),
                        "--dry-run",
                        "--repair",
                    ]
                )
            self.assertEqual(rc_dr, 0)
            dr_data = json.loads(buf_dr.getvalue())
            self.assertEqual(dr_data["artifact_kind"], "markdown")
            self.assertEqual(dr_data["repair_format"], "targeted_json_edits")
            self.assertTrue(dr_data["markdown_checks"]["has_single_outer_fence"])
            self.assertEqual(dr_data["markdown_checks"]["anchor_count"], 12)
            self.assertIn(
                "**Tiebreaker working**:",
                dr_data["markdown_checks"]["present_secondary_anchors"]["default_determination"],
            )
            critique = ee.parse_empirical_critique(json.dumps({"review": dr_data["review"]}))
            self.assertIsNotNone(critique)
            repair_prompt = dr_data["repair_prompt"]
            self.assertNotIn("```python", repair_prompt)
            self.assertIn('"edits"', repair_prompt)
            self.assertIn("outer ```markdown ... ``` copy fence", repair_prompt)
            self.assertIn("ablation anchors verbatim", repair_prompt)
            self.assertIn("secondary ablation anchors verbatim", repair_prompt)

            # validate_markdown_repair_edits preserves unrelated text and catches fence/anchor breaks
            v4_text = v4_path.read_text(encoding="utf-8")
            uniq_target = '"success" means every attendee\'s enjoyment.'
            uniq_repl = '"success" means each attendee\'s enjoyment.'
            ok, errs, patched = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": uniq_target, "replace": uniq_repl}],
            )
            self.assertTrue(ok, errs)
            self.assertIn(uniq_repl, patched)
            self.assertEqual(patched.replace(uniq_repl, uniq_target), v4_text)

            ok_fence, errs_fence, _ = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": uniq_target, "replace": "```python\nx=1\n```"}],
            )
            self.assertFalse(ok_fence)
            self.assertTrue(any("fence" in e.lower() for e in errs_fence))

            ok_anchor, errs_anchor, _ = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": "**Default Determination**", "replace": "**Ordering**"}],
            )
            self.assertFalse(ok_anchor)
            self.assertTrue(any("default_determination" in e for e in errs_anchor))

            # Renaming secondary B2 anchor must fail both secondary-anchor and 5-hit B2 ablation checks
            ok_sec, errs_sec, _ = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": "**Tiebreaker working**:", "replace": "**Selection working**:"}],
            )
            self.assertFalse(ok_sec)
            self.assertTrue(any("secondary ablation anchor" in e for e in errs_sec), errs_sec)
            self.assertTrue(any("5 residual" in e and "tiebreaker" in e for e in errs_sec), errs_sec)

            # Adding a new tiebreaker cue outside removed spans must also fail the B2 ablation check
            ok_new_tb, errs_new_tb, _ = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": uniq_target, "replace": uniq_target + " (See Tiebreaker 1.)"}],
            )
            self.assertFalse(ok_new_tb)
            self.assertTrue(any("tiebreaker" in e.lower() and "1 residual" in e for e in errs_new_tb), errs_new_tb)

            ok_dup, errs_dup, _ = epistemic_evolve_cr.validate_markdown_repair_edits(
                v4_text,
                [{"find": "the", "replace": "THE"}],
            )
            self.assertFalse(ok_dup)
            self.assertTrue(any("unique" in e.lower() for e in errs_dup))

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
                self.assertTrue((out_dir / "run_fingerprint.json").exists())
                self.assertEqual(
                    report["artifact_provenance"]["evaluated_artifact"],
                    "skill_deck_plus_rules",
                )
                self.assertTrue(report["artifact_provenance"]["held_out_v4_eval_required"])

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_evolve_incompatible_resume_fails_closed(self) -> None:
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "evo_resume"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "evolve",
                        "--out-dir",
                        str(out_dir),
                        "--max-cycles",
                        "0",
                        "--max-llm-calls",
                        "1",
                        "--backbone",
                        "evolutionary",
                        "--limit",
                        "1",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc, 0)
            fp_bytes = (out_dir / "run_fingerprint.json").read_bytes()
            state_bytes = (out_dir / "epistemic_state.json").read_bytes()
            report_bytes = (out_dir / "evolve_report.json").read_bytes()

            # Reusing existing out_dir without --resume fails closed
            with self.assertRaises(FileExistsError):
                epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "evolve",
                        "--out-dir",
                        str(out_dir),
                        "--max-cycles",
                        "0",
                        "--limit",
                        "1",
                        "--dry-run",
                    ]
                )

            # Resuming a dry-run directory in live mode must fail closed before any model call or file write
            with mock.patch.object(
                epistemic_evolve_cr,
                "run_claude_fresh",
                side_effect=AssertionError("must not call provider on incompatible resume"),
            ):
                with self.assertRaises(ValueError) as cm:
                    epistemic_evolve_cr.main(
                        base_flags
                        + [
                            "evolve",
                            "--out-dir",
                            str(out_dir),
                            "--max-cycles",
                            "0",
                            "--max-llm-calls",
                            "1",
                            "--backbone",
                            "evolutionary",
                            "--limit",
                            "1",
                            "--resume",
                        ]
                    )
                self.assertIn("mode", str(cm.exception))

            self.assertEqual((out_dir / "run_fingerprint.json").read_bytes(), fp_bytes)
            self.assertEqual((out_dir / "epistemic_state.json").read_bytes(), state_bytes)
            self.assertEqual((out_dir / "evolve_report.json").read_bytes(), report_bytes)

            # Resuming an unfingerprinted legacy directory fails closed
            (out_dir / "run_fingerprint.json").unlink()
            with self.assertRaises(ValueError):
                epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "evolve",
                        "--out-dir",
                        str(out_dir),
                        "--max-cycles",
                        "0",
                        "--max-llm-calls",
                        "1",
                        "--backbone",
                        "evolutionary",
                        "--limit",
                        "1",
                        "--dry-run",
                        "--resume",
                    ]
                )

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_evolve_live_caches_seed_propagates_timeout_counts_calls_and_guards_budget(self) -> None:
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []
        calls: list[dict[str, object]] = []

        def fake_claude(user_message: str, *, system_prompt=None, model="", timeout=300):
            calls.append({"user": user_message[:40], "timeout": timeout, "model": model})
            if user_message.startswith("Formalize the following text:"):
                return "P1 -> P2"
            return json.dumps({"justification": "Zero score stub.", "score": 0})

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "evo_live_56"
            buf = io.StringIO()
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=fake_claude):
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                    rc = epistemic_evolve_cr.main(
                        base_flags
                        + [
                            "evolve",
                            "--out-dir",
                            str(out_dir),
                            "--backbone",
                            "evolutionary",
                            "--max-cycles",
                            "0",
                            "--max-llm-calls",
                            "1",
                            "--timeout",
                            "17",
                            "--limit",
                            "2",
                        ]
                    )
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            n_items = report["shard_plan_summary"]["n_items"]
            self.assertEqual(n_items, 56)
            # Single-pass cached seed vector: 56 gen + 56 judge = 112 (NOT 336)
            self.assertEqual(len(calls), 112)
            self.assertTrue(all(c["timeout"] == 17 for c in calls))
            cb = report["cost_breakdown"]
            self.assertEqual(cb["eval_generation_calls"], 56)
            self.assertEqual(cb["eval_judge_calls"], 56)
            self.assertEqual(cb["total_eval_calls"], 112)
            self.assertEqual(cb["proposer_calls"], 0)
            self.assertEqual(cb["critic_calls"], 0)
            self.assertEqual(cb["total_provider_calls"], 112)
            self.assertEqual(report["summary"]["best_dev"], 0.0)
            self.assertEqual(
                report["artifact_provenance"]["evaluated_artifact"],
                "skill_deck_plus_rules",
            )
            self.assertTrue(report["artifact_provenance"]["held_out_v4_eval_required"])
            self.assertTrue((out_dir / "seed_eval_cache.json").exists())

            # Compatible --resume makes 0 additional provider calls
            calls.clear()
            buf2 = io.StringIO()
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=fake_claude):
                with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
                    rc2 = epistemic_evolve_cr.main(
                        base_flags
                        + [
                            "evolve",
                            "--out-dir",
                            str(out_dir),
                            "--backbone",
                            "evolutionary",
                            "--max-cycles",
                            "0",
                            "--max-llm-calls",
                            "1",
                            "--timeout",
                            "17",
                            "--limit",
                            "2",
                            "--resume",
                        ]
                    )
            self.assertEqual(rc2, 0)
            self.assertEqual(len(calls), 0)

            # --max-total-calls strictly bounds provider calls before live use
            calls.clear()
            guarded_dir = pathlib.Path(tmp) / "evo_guarded"
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=fake_claude):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(epistemic_evolve_cr.TotalCallBudgetExceeded):
                        epistemic_evolve_cr.main(
                            base_flags
                            + [
                                "evolve",
                                "--out-dir",
                                str(guarded_dir),
                                "--backbone",
                                "evolutionary",
                                "--max-cycles",
                                "0",
                                "--max-llm-calls",
                                "1",
                                "--max-total-calls",
                                "6",
                                "--timeout",
                                "17",
                                "--limit",
                                "2",
                            ]
                        )
            self.assertLessEqual(len(calls), 6)
            self.assertEqual(len(calls), 6)
            # Incremental persistence keeps the 3 completed generation/grade pairs across interruption
            partial_cache = json.loads((guarded_dir / "seed_eval_cache.json").read_text(encoding="utf-8"))
            self.assertEqual(len(partial_cache["entries"]), 3)
            self.assertFalse((guarded_dir / "seed_eval_cache.json.tmp").exists())

            # Resuming requires exactly 106 additional calls (53 remaining items * 2), not 112
            calls.clear()
            buf3 = io.StringIO()
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=fake_claude):
                with contextlib.redirect_stdout(buf3), contextlib.redirect_stderr(io.StringIO()):
                    rc3 = epistemic_evolve_cr.main(
                        base_flags
                        + [
                            "evolve",
                            "--out-dir",
                            str(guarded_dir),
                            "--backbone",
                            "evolutionary",
                            "--max-cycles",
                            "0",
                            "--max-llm-calls",
                            "1",
                            "--timeout",
                            "17",
                            "--limit",
                            "2",
                            "--resume",
                        ]
                    )
            self.assertEqual(rc3, 0)
            self.assertEqual(len(calls), 106)
            full_cache = json.loads((guarded_dir / "seed_eval_cache.json").read_text(encoding="utf-8"))
            self.assertEqual(len(full_cache["entries"]), 56)

    @unittest.skipIf(not HAS_EE, "epistemicevolution not installed and /tmp/epistemicevolution/src absent")
    def test_evolve_rejects_out_of_range_and_invalid_judge_scores(self) -> None:
        ee = _import_ee()
        deck = epistemic_evolve_cr.build_clear_reason_v4_deck(ee)
        sample_item = [{"id": "t_bad", "text": "P. Therefore Q.", "regime": "naturalistic"}]

        for bad_score in (99, 99.0, -1, 1.5, 3, True, False, "1", float("nan"), float("inf")):
            def _stub(user_message: str, *, system_prompt=None, model="", timeout=300, _s=bad_score):
                if user_message.startswith("Formalize the following text:"):
                    return "P -> Q"
                if isinstance(_s, float) and (math.isnan(_s) or math.isinf(_s)):
                    return '{"justification": "bad", "score": ' + ("NaN" if math.isnan(_s) else "Infinity") + "}"
                return json.dumps({"justification": "bad", "score": _s})

            cache: dict[str, dict[str, object]] = {}
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=_stub):
                with self.assertRaises(epistemic_evolve_cr.InvalidJudgeScoreError):
                    epistemic_evolve_cr.evaluate_deck_live(deck, sample_item, item_cache=cache)
            self.assertEqual(cache, {}, f"Invalid score {bad_score!r} must not be cached")

        # End-to-end cmd_evolve must fail closed when a judge returns 99 (never best_dev=99.0)
        base_flags = ["--ee-src", EE_SRC_ARG] if EE_SRC_ARG else []

        def fake_claude_99(user_message: str, *, system_prompt=None, model="", timeout=300):
            if user_message.startswith("Formalize the following text:"):
                return "P -> Q"
            return json.dumps({"justification": "Inflated stub.", "score": 99})

        with tempfile.TemporaryDirectory() as tmp:
            bad_dir = pathlib.Path(tmp) / "evo_bad_score"
            with mock.patch.object(epistemic_evolve_cr, "run_claude_fresh", side_effect=fake_claude_99):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(epistemic_evolve_cr.InvalidJudgeScoreError):
                        epistemic_evolve_cr.main(
                            base_flags
                            + [
                                "evolve",
                                "--out-dir",
                                str(bad_dir),
                                "--backbone",
                                "evolutionary",
                                "--max-cycles",
                                "0",
                                "--max-llm-calls",
                                "1",
                                "--limit",
                                "1",
                            ]
                        )
            self.assertFalse((bad_dir / "evolve_report.json").exists())

            # Tampered cached score on --resume also fails closed
            fp_doc = json.loads((bad_dir / "run_fingerprint.json").read_text(encoding="utf-8"))
            (bad_dir / "seed_eval_cache.json").write_text(
                json.dumps(
                    {
                        "run_fingerprint": fp_doc["run_fingerprint"],
                        "entries": {"fake_key": {"regime": "naturalistic", "score": 99.0, "justification": "tampered"}},
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(epistemic_evolve_cr.InvalidJudgeScoreError):
                epistemic_evolve_cr.main(
                    base_flags
                    + [
                        "evolve",
                        "--out-dir",
                        str(bad_dir),
                        "--backbone",
                        "evolutionary",
                        "--max-cycles",
                        "0",
                        "--max-llm-calls",
                        "1",
                        "--limit",
                        "1",
                        "--resume",
                    ]
                )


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

    @staticmethod
    def _eval_prop_formula(expr: str, env: dict[str, bool]) -> bool:
        """Minimal recursive-descent evaluator for propositional formulas."""
        tokens = re.findall(r"<->|->|[↔→∧∨&|¬~()]|[A-Z]", expr)
        pos = 0

        def peek() -> str | None:
            return tokens[pos] if pos < len(tokens) else None

        def parse_iff() -> bool:
            nonlocal pos
            val = parse_imp()
            while peek() in ("↔", "<->"):
                pos += 1
                rhs = parse_imp()
                val = val == rhs
            return val

        def parse_imp() -> bool:
            nonlocal pos
            val = parse_or()
            if peek() in ("→", "->"):
                pos += 1
                rhs = parse_imp()
                return (not val) or rhs
            return val

        def parse_or() -> bool:
            nonlocal pos
            val = parse_and()
            while peek() in ("∨", "|"):
                pos += 1
                rhs = parse_and()
                val = val or rhs
            return val

        def parse_and() -> bool:
            nonlocal pos
            val = parse_not()
            while peek() in ("∧", "&"):
                pos += 1
                rhs = parse_not()
                val = val and rhs
            return val

        def parse_not() -> bool:
            nonlocal pos
            if peek() in ("¬", "~"):
                pos += 1
                return not parse_not()
            return parse_atom()

        def parse_atom() -> bool:
            nonlocal pos
            tok = peek()
            if tok == "(":
                pos += 1
                val = parse_iff()
                if peek() != ")":
                    raise ValueError(f"Unclosed '(' in formula: {expr!r}")
                pos += 1
                return val
            if tok is None or not re.fullmatch(r"[A-Z]", tok):
                raise ValueError(f"Unexpected token {tok!r} in formula: {expr!r}")
            pos += 1
            return env[tok]

        out = parse_iff()
        if pos != len(tokens):
            raise ValueError(f"Trailing tokens {tokens[pos:]!r} in formula: {expr!r}")
        return out

    @classmethod
    def _extract_example3_formulas(cls, prompt_text: str) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
        ex3 = re.search(
            r"### Example 3:.*?(?=\n## Meta-Cognitive|\Z)", prompt_text, flags=re.DOTALL
        )
        assert ex3 is not None, "Example 3 section missing"
        block = ex3.group(0)

        def parse_numbered(section: str, expected_nums: tuple[int, ...]) -> dict[int, str]:
            found: dict[int, str] = {}
            for m in re.finditer(r"^(\d+)\.\s+([^\[\n]+)", section, flags=re.MULTILINE):
                num = int(m.group(1))
                if num in expected_nums:
                    found[num] = " ".join(m.group(2).strip().split())
            if set(found) != set(expected_nums):
                raise AssertionError(f"Expected numbered premises {expected_nums}, got {sorted(found)}")
            return found

        iter1 = re.search(r"\*\*Detailed Reconstruction\*\*:.*?Derivation:", block, flags=re.DOTALL)
        assert iter1 is not None, "Iteration 1 reconstruction missing"
        f_iter1 = parse_numbered(iter1.group(0), (1, 2, 3, 4, 5, 6))

        iter2_c1 = re.search(r"FACTUAL SUBARGUMENT:.*?∴", block, flags=re.DOTALL)
        iter2_c2 = re.search(r"NORMATIVE SUBARGUMENT:.*?∴", block, flags=re.DOTALL)
        assert iter2_c1 is not None and iter2_c2 is not None, "Iteration 2 chunks missing"
        f_iter2 = {}
        f_iter2.update(parse_numbered(iter2_c1.group(0), (1, 2, 3)))
        f_iter2.update(parse_numbered(iter2_c2.group(0), (4, 5, 6)))

        iter4 = re.search(r"\*\*Compressed Version\*\*:.*?∴", block, flags=re.DOTALL)
        assert iter4 is not None, "Iteration 4 compressed version missing"
        f_iter4: dict[int, str] = {}
        for m in re.finditer(r"^([1-3])\.\s+([^\[\n]+)", iter4.group(0), flags=re.MULTILINE):
            num = int(m.group(1))
            # Extract trailing parenthesized propositional formula before bracket tag
            body = m.group(2).strip()
            paren_matches = re.findall(r"\(([^()]*|(?:\([^()]*\)[^()]*)+)\)\s*$", body)
            if not paren_matches:
                raise AssertionError(f"Could not extract Iteration 4 formula from: {body!r}")
            f_iter4[num] = paren_matches[-1].strip()
        assert set(f_iter4) == {1, 2, 3}
        return f_iter1, f_iter2, f_iter4

    def _verify_example3_entailment_and_independence(self, prompt_text: str) -> None:
        vars6 = ("C", "H", "B", "E", "J", "T")
        all_rows = list(itertools.product((False, True), repeat=6))
        self.assertEqual(len(all_rows), 64)

        f_iter1, f_iter2, f_iter4 = self._extract_example3_formulas(prompt_text)
        expected_normalized = {
            1: "C",
            2: "C → H",
            3: "H → B",
            4: "E",
            5: "(H & B & E) → J",
            6: "J → T",
        }
        self.assertEqual(f_iter1, expected_normalized)
        self.assertEqual(f_iter2, expected_normalized)

        for label, formulas in (("Iteration 1", f_iter1), ("Iteration 2", f_iter2)):
            ordered = [formulas[i] for i in range(1, 7)]
            joint_countermodels = [
                row
                for row in all_rows
                if all(self._eval_prop_formula(fm, dict(zip(vars6, row))) for fm in ordered)
                and not row[5]
            ]
            self.assertEqual(
                joint_countermodels,
                [],
                f"{label} failed entailment with countermodels: {joint_countermodels}",
            )
            for omit_idx in range(6):
                witnesses = []
                for row in all_rows:
                    env = dict(zip(vars6, row))
                    vals = [self._eval_prop_formula(fm, env) for fm in ordered]
                    if all(v for j, v in enumerate(vals) if j != omit_idx) and not vals[omit_idx] and not row[5]:
                        witnesses.append(row)
                self.assertGreater(
                    len(witnesses),
                    0,
                    f"{label}: expected independence witness when withholding premise {omit_idx + 1}",
                )
                if omit_idx == 5:
                    self.assertIn((True, True, True, True, True, False), witnesses)

        # Iteration 4 compressed reconstruction: full 3-premise entailment, independence, and normalized formulas
        ordered4 = [f_iter4[i] for i in range(1, 4)]
        iter4_countermodels = [
            row
            for row in all_rows
            if all(self._eval_prop_formula(fm, dict(zip(vars6, row))) for fm in ordered4)
            and not row[5]
        ]
        self.assertEqual(
            iter4_countermodels,
            [],
            f"Iteration 4 failed entailment with countermodels: {iter4_countermodels}",
        )
        for omit_idx in range(3):
            witnesses4 = []
            for row in all_rows:
                env = dict(zip(vars6, row))
                vals = [self._eval_prop_formula(fm, env) for fm in ordered4]
                if all(v for j, v in enumerate(vals) if j != omit_idx) and not vals[omit_idx] and not row[5]:
                    witnesses4.append(row)
            self.assertGreater(
                len(witnesses4),
                0,
                f"Iteration 4: expected independence witness when withholding premise {omit_idx + 1}",
            )
        self.assertEqual(
            f_iter4,
            {
                1: "C & H",
                2: "H → B",
                3: "(H & B) → T",
            },
        )
        # Iteration 4 formula 3 equals (H & B) → T on all assignments and does not entail E & J
        self.assertEqual(
            [self._eval_prop_formula(f_iter4[3], dict(zip(vars6, r))) for r in all_rows],
            [(not (r[1] and r[2])) or r[5] for r in all_rows],
        )
        gloss_countermodel = {"C": True, "H": True, "B": True, "E": False, "J": False, "T": True}
        self.assertTrue(self._eval_prop_formula(f_iter4[3], gloss_countermodel))
        self.assertFalse(gloss_countermodel["E"] and gloss_countermodel["J"])

    def test_example3_premise_independence_witnesses(self) -> None:
        v4_text = (REPO_ROOT / "prompts" / "v4_2026.md").read_text(encoding="utf-8")
        self._verify_example3_entailment_and_independence(v4_text)

        # Failing regression fixture (mutation test): reversing J → T to T → J in either iteration fails
        vars6 = ("C", "H", "B", "E", "J", "T")
        bad_env = dict(zip(vars6, (True, True, True, True, True, False)))
        mutated_iter1 = v4_text.replace("6. J → T         [IMPLICIT - CR]", "6. T → J         [IMPLICIT - CR]", 1)
        self.assertNotEqual(mutated_iter1, v4_text)
        f1_mut, _, _ = self._extract_example3_formulas(mutated_iter1)
        self.assertTrue(all(self._eval_prop_formula(f1_mut[i], bad_env) for i in range(1, 7)))
        self.assertFalse(bad_env["T"])
        with self.assertRaises(AssertionError):
            self._verify_example3_entailment_and_independence(mutated_iter1)

        mutated_iter2 = v4_text.replace("6. J → T           [IMPLICIT - CR]", "6. T → J           [IMPLICIT - CR]", 1)
        self.assertNotEqual(mutated_iter2, v4_text)
        _, f2_mut, _ = self._extract_example3_formulas(mutated_iter2)
        self.assertTrue(all(self._eval_prop_formula(f2_mut[i], bad_env) for i in range(1, 7)))
        self.assertFalse(bad_env["T"])
        with self.assertRaises(AssertionError):
            self._verify_example3_entailment_and_independence(mutated_iter2)

        # Failing regression fixture: reversing Iteration 4's H → B to B → H fails entailment (C=H=True, B=T=False)
        iter4_orig_line = "2. Climate change with a material anthropogenic contribution has harmful effects (H → B)"
        iter4_mut_line = "2. Climate change with a material anthropogenic contribution has harmful effects (B → H)"
        mutated_iter4 = v4_text.replace(iter4_orig_line, iter4_mut_line, 1)
        self.assertNotEqual(mutated_iter4, v4_text)
        _, _, f4_mut = self._extract_example3_formulas(mutated_iter4)
        iter4_bad_env = dict(zip(vars6, (True, True, False, False, False, False)))
        self.assertTrue(all(self._eval_prop_formula(f4_mut[i], iter4_bad_env) for i in range(1, 4)))
        self.assertFalse(iter4_bad_env["T"])
        with self.assertRaises(AssertionError) as mut4_ctx:
            self._verify_example3_entailment_and_independence(mutated_iter4)
        self.assertIn("Iteration 4 failed entailment", str(mut4_ctx.exception))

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
