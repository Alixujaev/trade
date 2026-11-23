"""scripts/freeze_oos_protocol.py: write or verify the frozen historical OOS protocol (offline; no market data).

    python -m scripts.freeze_oos_protocol --out artifacts/designs/breakout-retest-oos-v1.json
    python -m scripts.freeze_oos_protocol --verify artifacts/designs/breakout-retest-oos-v1.json --sha256 <hash>

Writing is write-once (an existing file is never overwritten). Verification checks canonical form, the embedded
hash and the pinned hash (backtest/oos_protocol.py::verify_frozen) and exits non-zero on any mismatch. Neither mode
reads market data or runs the strategy.
"""

from __future__ import annotations

import argparse
import sys

from backtest.oos_protocol import OOSProtocolError, verify_frozen, write_frozen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--out")
    g.add_argument("--verify")
    ap.add_argument("--sha256")
    a = ap.parse_args(argv)
    if a.out:
        spec = write_frozen(a.out)
        w = spec["temporal"]["candidate_oos_window"]
        print(f"FROZEN {spec['experiment_id']} v{spec['protocol_version']}: window {w['first_session']}..."
              f"{w['last_session']} ({int(w['n_sessions'])} sessions); governance {spec['governance']['status']}; "
              f"protocol_hash {spec['protocol_hash']} -> {a.out}")
        return 0
    if not a.sha256:
        print("--verify requires --sha256", file=sys.stderr)
        return 2
    try:
        spec = verify_frozen(a.verify, a.sha256)
    except OOSProtocolError as exc:
        print(f"OOS PROTOCOL REJECTED: {exc}", file=sys.stderr)
        return 1
    print(f"VERIFIED {spec['experiment_id']} {spec['protocol_hash']}; governance {spec['governance']['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
