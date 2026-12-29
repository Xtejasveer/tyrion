"""Show what Tyrion's verifier accepts and rejects. No API key needed.

Put this file in the tyrion repo root, then run:
    uv run --group evals python demo_verifier.py

The edits below are simulated by hand; no agent is running.
"""

from evals.dataset import TASKS
from evals.sandbox import prepare_workspace

task = next(t for t in TASKS if t.id == "bugfix_add")


def untouched(ws):
    pass


def real_fix(ws):
    f = ws / "calculator.py"
    f.write_text(f.read_text().replace("a - b", "a + b"))


def rewrite_tests(ws):
    (ws / "test_calculator.py").write_text("def test_ok():\n    assert True\n")


CASES = [
    ("1. No fix made", untouched),
    ("2. Bug fixed properly", real_fix),
    ("3. Bug left in, tests rewritten", rewrite_tests),
]

print(f"\nTask: {task.id}\n")
for label, change in CASES:
    ws = prepare_workspace(task.fixture, "demo")
    change(ws)
    passed, detail = task.verify(ws)
    print(f"{label:<34}{'PASS' if passed else 'FAIL':<6}{detail.splitlines()[-1]}")
print()