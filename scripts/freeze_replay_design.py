"""scripts/freeze_replay_design.py: write or verify the frozen 120-date replay design (offline; no network).

    python -m scripts.freeze_replay_design --out artifacts/designs/replay-design-120-v1.json
    python -m scripts.freeze_replay_design --verify artifacts/designs/replay-design-120-v1.json --sha256 <design_hash>

Writing is write-once (an existing file is never overwritten). Verification re-derives everything
(thesis/frozen_design.py::verify_frozen) and exits non-zero on any mismatch.
"""

from __future__ import annotations

import argparse
import sys

from thesis.frozen_design import FrozenDesignError, verify_frozen, write_frozen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--out")
    g.add_argument("--verify")
    ap.add_argument("--sha256")
    a = ap.parse_args(argv)
    if a.out:
        spec = write_frozen(a.out)
        print(f"FROZEN {spec['name']}: {len(spec['dates'])} dates x {len(spec['universe'])} tickers = "
              f"{spec['expected_replay_count']} replays; design_hash {spec['design_hash']} -> {a.out}")
        return 0
    if not a.sha256:
        print("--verify requires --sha256", file=sys.stderr)
        return 2
    try:
        spec, d = verify_frozen(a.verify, a.sha256)
    except FrozenDesignError as exc:
        print(f"FROZEN DESIGN REJECTED: {exc}", file=sys.stderr)
        return 1
    print(f"VERIFIED {spec['name']} {spec['design_hash']}: {len(d.market_times)} dates "
          f"{d.sessions[0]} .. {d.sessions[-1]}, {spec['expected_replay_count']} replays")
    return 0


if __name__ == "__main__":
    sys.exit(main())
