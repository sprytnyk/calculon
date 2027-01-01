import ast
import json
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def examples() -> dict[str, str]:
    cases = {}
    for name in ("test_engine.py", "test_uk.py", "test_timeline_rules.py"):
        tree = ast.parse((ROOT / "tests" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if any(char.isdigit() for char in node.value):
                cases.setdefault(node.value, f"{name}:{node.lineno}")
    for lang in ("en", "uk"):
        path = ROOT / "calculon" / "help" / f"help_{lang}.txt"
        cases[path.read_text(encoding="utf-8").format(group=",", point=".")] = path.name
    for depth in (50, 150, 200, 210, 220):
        cases["1*(" * depth + "1" + ")" * depth] = f"{depth} nested products"
    return cases


def evaluate() -> None:
    sys.path.insert(0, str(Path.cwd()))
    from calculon.engine import evaluate_sheet
    from tests.engine_data import CONFIG, RATES

    logging.disable(logging.CRITICAL)
    print(json.dumps([repr(evaluate_sheet(text, RATES, CONFIG)) for text in json.load(sys.stdin)]))


def compare() -> int:
    from scripts.dev_report import snapshot

    cases = examples()
    inputs = json.dumps(list(cases))

    def run(source: Path) -> list[str]:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--evaluate"],
            cwd=source,
            input=inputs,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    with tempfile.TemporaryDirectory() as scratch:
        before = run(snapshot("HEAD", Path(scratch)))
        after = run(ROOT)
    differences = 0
    for label, old, new in zip(cases.values(), before, after, strict=True):
        if old != new:
            differences += 1
            print(f"{label}\n  HEAD {old[:180]}\n  work {new[:180]}")
    print(f"{len(cases)} comparisons, {differences} differences")
    return int(bool(differences))


if __name__ == "__main__":
    if sys.argv[1:] == ["--evaluate"]:
        evaluate()
    else:
        sys.exit(compare())
