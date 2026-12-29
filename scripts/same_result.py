"""Fail if two evaluation reports differ in anything but the time they took."""

import json
import sys
from pathlib import Path


def load(path: str) -> dict:
    report = json.loads(Path(path).read_text())
    for key in ("seconds", "replayed"):
        report["model"].pop(key)
    return report


if load(sys.argv[1]) != load(sys.argv[2]):
    sys.exit("the results are not the published ones")
print("same results")
