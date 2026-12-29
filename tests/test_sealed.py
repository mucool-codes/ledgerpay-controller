"""The planted answers must stay out of reach of everything that produces a finding."""

import ast
import json
from pathlib import Path

from controller import world
from controller.match import DATA, load_evidence, match

CODE = Path(world.__file__).parent


def test_only_the_generator_and_the_scorer_touch_the_answers():
    named = {f.name for f in CODE.glob("*.py") if "answers.json" in f.read_text()}
    assert named == {"world.py", "evaluate.py"}


def test_nothing_that_decides_imports_them():
    for name in ("match", "tools", "rules", "guard", "agent", "llm", "run", "audit", "web"):
        tree = ast.parse((CODE / f"{name}.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module not in {"world", "evaluate", "wording"}, name


def test_evidence_does_not_leak_the_cause():
    for day in ("dev", "test"):
        evidence = json.loads((DATA / day / "evidence.json").read_text())
        for m in evidence["mail"]:
            assert set(m) == {"id", "subject", "body"}
        for s in evidence["statement"]:
            assert set(s) == {"id", "direction", "amount", "narration"}


def test_the_days_can_be_rebuilt_exactly():
    for day in ("dev", "test"):
        evidence, answers = world.build(day)
        assert evidence == json.loads((DATA / day / "evidence.json").read_text())
        assert answers == json.loads((DATA / day / "answers.json").read_text())


def test_the_matcher_finds_every_planted_fault_and_nothing_else():
    for day in ("dev", "test"):
        found = match(load_evidence(day))
        planted = json.loads((DATA / day / "answers.json").read_text())
        assert {c.id for c in found.cases} == set(planted)
        assert found.ledger_problems == 0
