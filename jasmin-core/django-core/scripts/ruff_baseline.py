#!/usr/bin/env python
"""Frozen-baseline gate for the ruff hygiene rules.

Why a baseline
--------------
``[tool.ruff.lint] select`` carries two kinds of rule. The strict set
(``E,F,B,BLE,UP,I``, the Django-style ``W291,W293,G004,RUF005,DJ012`` and
``RUF100,DTZ,T20,PERF,S``) is clean and contributes no baseline entry — a finding
there is a defect introduced by the change under review. The hygiene set (``N``
naming, ``C901`` complexity, ``PLR0913``/``PLR0915`` signature and function
size) carries 201 accepted findings. Blocking every pull request on all of them
would stop delivery; holding the count still and refusing new ones does not.

``ruff-baseline.txt`` records exactly the findings accepted at the last
``freeze``; ``baseline_gate.py`` holds the ratchet that ``check`` and ``freeze``
run against it. Because ruff bakes the measured value into the message (``too
complex (13 > 10)``), a function that gets MORE complex changes its key and
reads as a new finding — the numbers ratchet down too, not just the count.

How precise a key is depends on the rule. ``C901`` names the function it
measured (```save`` is too complex (11 > 10)``), so its key is per-function.
``PLR0913``/``PLR0915`` name none — "Too many parameters in function definition
(7 > 5)" is the whole message — so two same-sized functions in one file share a
key, and fixing one while adding another of the same size in that file nets out
to no change. The measured value in the message still ratchets, and the 56
``C901`` entries are unaffected.

Usage
-----
    poetry run python scripts/ruff_baseline.py check    # CI gate
    poetry run python scripts/ruff_baseline.py freeze   # after fixing findings
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from baseline_gate import ROOT, BaselineGate, Findings

TARGETS = ["apps", "config", "core", "scripts"]


def run_ruff() -> list[dict]:
    """Return ruff's findings as parsed JSON. Exits non-zero only on a crash."""
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *TARGETS, "--output-format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    # 0 = clean, 1 = findings, anything else = bad invocation / internal error.
    if proc.returncode not in (0, 1):
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"ruff failed to run (exit {proc.returncode}).")
    return json.loads(proc.stdout or "[]")


def parse(findings: list[dict]) -> Findings:
    """Split ruff's findings into a countable key set plus the real locations.

    A key is ``path: CODE message``.
    """
    counts: Counter[str] = Counter()
    locations: dict[str, list[str]] = {}
    for finding in findings:
        path = Path(finding["filename"])
        try:
            rel = path.relative_to(ROOT).as_posix()
        except ValueError:  # ruff ran outside ROOT — keep the absolute path
            rel = path.as_posix()
        key = f"{rel}: {finding['code']} {finding['message']}"
        counts[key] += 1
        locations.setdefault(key, []).append(f"{rel}:{finding['location']['row']}")
    return counts, locations


GATE = BaselineGate(
    tool="ruff",
    description=(
        "ruff baseline — hygiene findings that predate the naming/complexity gate."
    ),
    findings=lambda: parse(run_ruff()),
    new_findings_heading="New ruff findings (not in the baseline):",
    new_findings_advice=(
        "Fix them — split the function, name the\nvariable properly, or group the "
        "arguments into a dataclass. Baselining a NEW\nfinding defeats the gate."
    ),
)


if __name__ == "__main__":
    raise SystemExit(GATE.main(__doc__))
