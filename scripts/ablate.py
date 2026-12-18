#!/usr/bin/env python3
"""Header-based section removal utility for ablation testing.

Removes named sections from a markdown prompt file, identified by
bold headers (**Header**:) or ### markdown headers. Used to produce
ablated variants of the Clear Reason prompt for controlled experiments.

Usage:
    python3 scripts/ablate.py <prompt_file> <section_id>
    python3 scripts/ablate.py <prompt_file> <section_id> --output-dir out/
    python3 scripts/ablate.py --list
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

ABLATION_HEADERS = {
    "constitutive_ambiguity": "**Constitutive Ambiguity Check**:",
    "causal_conjunction": "**causal connections disguised as conjunctions**",
    "form_recognition": "**Form Recognition**:",
    "pre_stripping_diagnostic": "**Pre-Stripping Diagnostic**:",
    "text_type_determination": "**Text-Type Determination**:",
    "default_determination": "**Default Determination**",
    "exformation_inventory": "### Exformation Inventory",
    "circumference_check": "**Circumference Check**:",
    "deep_audit": "**Deep Audit**",
    # v4 additions
    "inhabitation_discharge": "**Inhabitation and Discharge**:",
    "scoped_walks": "### d.1 Scoped Walks",
    "branch_indexed_verdicts": "**Branch-indexed verdicts**:",
}

# Sections removed as a whole block: from the header down to the next
# markdown header of the same or higher level, taking any **Bold**:
# sub-headers inside it along.  Used for sections whose body is itself
# organised under bold sub-headers (e.g. §d.1's Trigger / Protocol).
BLOCK_ABLATIONS = {"scoped_walks"}

# Numbered-list single-item ablations: stop at the next numbered item,
# blank line, or header rather than running until the next bold header.
SINGLE_ITEM_ABLATIONS = {"causal_conjunction"}


def _header_level(line: str) -> int | None:
    """Return the effective header level of a line, or None if not a header.

    - ``### ...`` style headers use their native level (e.g. 3).
    - ``**Bold**:`` style headers, horizontal rules (``---``), code fences
      (`` ``` ``), and standalone ``Remember:`` headings are treated as level 4.
    """
    md_match = re.match(r"^(#{1,6})\s", line)
    if md_match:
        return len(md_match.group(1))

    if re.match(r"^\*\*[^*]+\*\*", line):
        return 4

    if (
        re.match(r"^---+\s*$", line)
        or re.match(r"^```", line)
        or re.match(r"^Remember:\s*$", line)
    ):
        return 4

    return None


def _collapse_blank_lines(lines: list[str]) -> list[str]:
    """Collapse runs of consecutive blank lines into a single blank line."""
    cleaned: list[str] = []
    blank_run = 0
    for line in lines:
        if line.strip() == "":
            blank_run += 1
            if blank_run <= 1:
                cleaned.append(line)
        else:
            blank_run = 0
            cleaned.append(line)
    return cleaned


def ablate_section(
    prompt_text: str,
    section_header: str,
    whole_block: bool = False,
    single_item: bool = False,
) -> str:
    """Remove a named section from the prompt text.

    A "section" is one contiguous block: the header line and all
    non-header content following it, up to (but not including) the
    next line that is itself a header of *any* kind — regardless of
    level.  This means each ablation removes exactly one block of
    content without consuming sibling or child sections.

    Header detection: ``### ...`` markdown headers, ``**Bold**:``
    patterns at the start of a line, horizontal rules (``---``),
    code fences (`` ``` ``), and standalone ``Remember:`` headings are
    recognised as boundaries.

    With *whole_block*, the section instead runs to the next markdown
    header of the same or higher level, so bold sub-headers inside it
    are removed with it.

    With *single_item*, the section runs only until the next numbered
    list item (``1. ...``), blank line, or header.

    Args:
        prompt_text: The full markdown prompt as a string.
        section_header: The literal header text that starts the section
            to remove (e.g. ``"**Deep Audit**"``).
        whole_block: Remove sub-headers too (see above).
        single_item: Remove a single numbered list item (see above).

    Returns:
        The prompt text with the target section removed and any
        resulting runs of multiple blank lines collapsed to a single
        blank line.

    Raises:
        ValueError: If *section_header* is not found in the prompt.
    """
    lines = prompt_text.split("\n")

    start_idx: int | None = None
    for i, line in enumerate(lines):
        if section_header in line:
            start_idx = i
            break

    if start_idx is None:
        raise ValueError(
            f"Section header not found in prompt: {section_header!r}"
        )

    # Walk forward from the line after the header.  Stop at the first
    # line that is itself a header of any kind — don't use level
    # comparison, which would cause higher-level headers (like ###) to
    # swallow subordinate headers (like **Bold**:) that are actually
    # separate ablation targets.
    end_idx = len(lines)
    start_md = re.match(r"^(#{1,6})\s", lines[start_idx])
    for i in range(start_idx + 1, len(lines)):
        if whole_block and start_md:
            md = re.match(r"^(#{1,6})\s", lines[i])
            if md and len(md.group(1)) <= len(start_md.group(1)):
                end_idx = i
                break
        elif single_item:
            if (
                lines[i].strip() == ""
                or re.match(r"^\d+\.\s", lines[i])
                or _header_level(lines[i]) is not None
            ):
                end_idx = i
                break
        elif _header_level(lines[i]) is not None:
            end_idx = i
            break

    result_lines = lines[:start_idx] + lines[end_idx:]
    cleaned = _collapse_blank_lines(result_lines)
    return "\n".join(cleaned)


def _strip_tiebreaker_working(prompt_text: str) -> str:
    """Remove any **Tiebreaker working**: paragraph(s) left in examples."""
    lines = prompt_text.split("\n")
    out_lines: list[str] = []
    i = 0
    while i < len(lines):
        if re.match(r"^\s*\*\*Tiebreaker working\*\*:", lines[i]):
            i += 1
            while (
                i < len(lines)
                and lines[i].strip() != ""
                and _header_level(lines[i]) is None
            ):
                i += 1
            continue
        out_lines.append(lines[i])
        i += 1
    return "\n".join(_collapse_blank_lines(out_lines))


def _strip_pre_stripping_dangling_sentence(prompt_text: str) -> str:
    """Strip dangling diagnostic back-reference from **Default**: paragraph."""
    sentence = "The diagnostic above identifies the exceptions, not the rule."
    if sentence not in prompt_text:
        return prompt_text

    lines = prompt_text.split("\n")
    out_lines: list[str] = []
    in_default_para = False
    for line in lines:
        if line.strip() == "":
            in_default_para = False
            out_lines.append(line)
            continue
        if re.match(r"^\s*\*\*Default\*\*:", line):
            in_default_para = True
        elif _header_level(line) is not None:
            in_default_para = False

        if in_default_para and sentence in line:
            cleaned_line = re.sub(r"[ \t]+" + re.escape(sentence), "", line)
            cleaned_line = re.sub(
                r"^[ \t]*" + re.escape(sentence) + r"[ \t]*", "", cleaned_line
            )
            if cleaned_line.strip() == "":
                continue
            out_lines.append(cleaned_line.rstrip())
        else:
            out_lines.append(line)

    return "\n".join(_collapse_blank_lines(out_lines))


def ablate_by_id(prompt_text: str, section_id: str) -> str:
    """Remove the section registered under *section_id* from *prompt_text*."""
    header = ABLATION_HEADERS[section_id]
    result = ablate_section(
        prompt_text,
        header,
        whole_block=section_id in BLOCK_ABLATIONS,
        single_item=section_id in SINGLE_ITEM_ABLATIONS,
    )
    if section_id == "default_determination":
        result = _strip_tiebreaker_working(result)
    elif section_id == "pre_stripping_diagnostic":
        result = _strip_pre_stripping_dangling_sentence(result)
    return result


def get_ablated_prompt(prompt_path: str, section_id: str) -> str:
    """Read a prompt file and return it with the named section removed.

    Args:
        prompt_path: Path to the markdown prompt file.
        section_id: Key into :data:`ABLATION_HEADERS` identifying which
            section to remove.

    Returns:
        The ablated prompt text.

    Raises:
        KeyError: If *section_id* is not a recognised ablation target.
        FileNotFoundError: If *prompt_path* does not exist.
        ValueError: If the header is not found in the file contents.
    """
    if section_id not in ABLATION_HEADERS:
        available = ", ".join(sorted(ABLATION_HEADERS))
        raise KeyError(
            f"Unknown section_id {section_id!r}. "
            f"Available sections: {available}"
        )

    with open(prompt_path, "r", encoding="utf-8") as fh:
        prompt_text = fh.read()

    return ablate_by_id(prompt_text, section_id)


def generate_ablation_file(
    prompt_path: str, section_id: str, output_dir: str
) -> str:
    """Write an ablated prompt variant to disk.

    The output file is named ``<vN>_no_<section_id>.md`` inside
    *output_dir*, where ``<vN>`` is the version prefix of the source
    file name (e.g. ``v4`` for ``v4_2026.md``; ``v3`` if none).

    Args:
        prompt_path: Path to the source markdown prompt file.
        section_id: Key into :data:`ABLATION_HEADERS`.
        output_dir: Directory to write the ablated file into.

    Returns:
        The absolute path of the written file.
    """
    ablated = get_ablated_prompt(prompt_path, section_id)

    os.makedirs(output_dir, exist_ok=True)
    prefix_match = re.match(r"^(v\d+)", os.path.basename(prompt_path))
    prefix = prefix_match.group(1) if prefix_match else "v3"
    filename = f"{prefix}_no_{section_id}.md"
    out_path = os.path.join(output_dir, filename)

    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(ablated)

    return os.path.abspath(out_path)


def run_check(versions_file: str | None = None) -> int:
    """Verify ABLATION_HEADERS and all ablation entries in prompt_versions.json."""
    if versions_file:
        versions_path = pathlib.Path(versions_file)
    else:
        cwd_candidate = pathlib.Path("prompt_versions.json")
        repo_candidate = pathlib.Path(__file__).resolve().parent.parent / "prompt_versions.json"
        versions_path = cwd_candidate if cwd_candidate.exists() else repo_candidate

    if not versions_path.exists():
        print(f"Error: prompt_versions file not found: {versions_path}", file=sys.stderr)
        return 1

    with versions_path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)

    ok = True
    json_headers = payload.get("ablation_headers")
    if json_headers != ABLATION_HEADERS:
        ok = False
        print("Error: ABLATION_HEADERS does not match prompt_versions.json['ablation_headers'].", file=sys.stderr)
        if isinstance(json_headers, dict):
            missing_in_json = sorted(set(ABLATION_HEADERS) - set(json_headers))
            extra_in_json = sorted(set(json_headers) - set(ABLATION_HEADERS))
            mismatched = sorted(
                k for k in set(ABLATION_HEADERS) & set(json_headers)
                if ABLATION_HEADERS[k] != json_headers[k]
            )
            if missing_in_json:
                print(f"  Missing in JSON: {missing_in_json}", file=sys.stderr)
            if extra_in_json:
                print(f"  Extra in JSON:   {extra_in_json}", file=sys.stderr)
            if mismatched:
                print(f"  Value mismatch:  {mismatched}", file=sys.stderr)
    else:
        print(f"OK: ABLATION_HEADERS matches {versions_path} ({len(ABLATION_HEADERS)} headers).")

    base_dir = versions_path.resolve().parent
    checked_count = 0
    for version in payload.get("versions", []):
        if not isinstance(version, dict):
            continue
        section_id = version.get("ablate_section")
        if version.get("type") != "ablation" and not section_id:
            continue
        checked_count += 1
        vid = version.get("id", "<unknown>")
        prompt_file = version.get("system_prompt_file")
        if not section_id:
            ok = False
            print(f"Error: Ablation {vid!r} is missing 'ablate_section'.", file=sys.stderr)
            continue
        if not prompt_file:
            ok = False
            print(f"Error: Ablation {vid!r} is missing 'system_prompt_file'.", file=sys.stderr)
            continue
        prompt_path = pathlib.Path(prompt_file)
        if not prompt_path.is_absolute():
            prompt_path = base_dir / prompt_path
        try:
            original = prompt_path.read_text(encoding="utf-8")
            ablated = get_ablated_prompt(str(prompt_path), section_id)
            if ablated == original:
                ok = False
                print(
                    f"Error: Ablation {vid!r} ({section_id}) made no change to {prompt_file}.",
                    file=sys.stderr,
                )
            else:
                print(f"OK: {vid} ({section_id} -> {prompt_file})")
        except (KeyError, FileNotFoundError, ValueError) as exc:
            ok = False
            print(f"Error: Ablation {vid!r} failed: {exc}", file=sys.stderr)

    print(f"Checked {checked_count} ablation entries.")
    return 0 if ok else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Remove a named section from a markdown prompt for ablation testing.",
    )
    parser.add_argument(
        "prompt_file",
        nargs="?",
        help="Path to the markdown prompt file.",
    )
    parser.add_argument(
        "section_id",
        nargs="?",
        help="Ablation section identifier (see --list).",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Write ablated prompt to this directory instead of stdout.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        dest="list_sections",
        help="List available section IDs and exit.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify ABLATION_HEADERS sync and test all ablations in prompt_versions.json.",
    )
    parser.add_argument(
        "--versions",
        default=None,
        help="Optional path to prompt_versions.json for --check.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.list_sections:
        for sid, header in sorted(ABLATION_HEADERS.items()):
            print(f"  {sid:30s} {header}")
        return 0

    if args.check:
        return run_check(args.versions)

    if not args.prompt_file or not args.section_id:
        parser.error("prompt_file and section_id are required (or use --list / --check)")

    try:
        if args.output_dir:
            path = generate_ablation_file(
                args.prompt_file, args.section_id, args.output_dir
            )
            print(path)
        else:
            ablated = get_ablated_prompt(args.prompt_file, args.section_id)
            print(ablated)
    except (KeyError, FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
