"""Summarize site/data/state_runs.json: miles per label."""
import json
from collections import defaultdict
from pathlib import Path

runs = json.loads((Path(__file__).resolve().parent.parent / "site/data/state_runs.json").read_text())
tot = defaultdict(float)
for r in runs:
    tot[r["state"]] += r["to"] - r["from"]
for k, v in sorted(tot.items(), key=lambda kv: -kv[1]):
    print(f"{k:<8} {v:7.1f}")
print("sum", round(sum(tot.values()), 1))
for r in runs:
    print(f"  {r['from']:8.2f} {r['to']:8.2f}  {r['state']}")
