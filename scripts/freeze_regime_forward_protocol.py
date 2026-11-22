"""scripts/freeze_regime_forward_protocol.py: write (once) or verify the forward regime-stratification protocol.

    python -m scripts.freeze_regime_forward_protocol --out artifacts/designs/breakout-retest-regime-forward-v1.json
    python -m scripts.freeze_regime_forward_protocol --verify artifacts/designs/breakout-retest-regime-forward-v1.json --sha256 <hash>

--out also writes the governance status record next to it (`.governance.json`, write-once). No market data is read.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from backtest.regime_forward_protocol import ProtocolError, governance_record, json_bytes, verify_frozen, write_frozen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--out")
    g.add_argument("--verify")
    ap.add_argument("--sha256")
    a = ap.parse_args(argv)
    if a.out:
        spec = write_frozen(a.out)
        gov = governance_record(spec)
        gp = Path(a.out).with_suffix(".governance.json")
        with open(gp, "xb") as f:
            f.write(json_bytes(gov))
        w = spec["window"]
        print(f"FROZEN {spec['experiment_id']}: window {w['first_session']}..{w['last_session']} "
              f"({int(w['n_sessions'])} sessions); status {gov['status']}; protocol_hash {spec['protocol_hash']}")
        return 0
    if not a.sha256:
        print("--verify requires --sha256", file=sys.stderr)
        return 2
    try:
        spec = verify_frozen(a.verify, a.sha256)
    except ProtocolError as exc:
        print(f"PROTOCOL REJECTED: {exc}", file=sys.stderr)
        return 1
    print(f"VERIFIED {spec['experiment_id']} {spec['protocol_hash']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
