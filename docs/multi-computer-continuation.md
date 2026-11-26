# Multi-computer continuation (2026-11-24)

This document explains how to continue the research on a second computer from the canonical GitHub state:
- repository `https://github.com/Alixujaev/trade`;
- branch `feature/day-trading-research`.

The rule is simple: **git carries code, research artifacts, frozen protocols and pinned manifests. Market data never
goes into git.** Market data comes from the private research-data vault or from a manual copy. Every copy is checked
against the hashes listed here.

## 1. Fresh clone

```bash
git clone https://github.com/Alixujaev/trade.git C:/src/trade     # short path on Windows (MAX_PATH)
cd C:/src/trade
git switch feature/day-trading-research
git log -1 --format=%H                                              # must equal the pushed HEAD
python -m venv .venv                                                # Python 3.13 (CI uses 3.13)
.venv/Scripts/pip install -r requirements.txt                       # Linux/macOS: .venv/bin/pip
copy .env.example .env                                              # fill real keys locally; never commit .env
```

Already cloned:

```bash
git fetch origin
git switch feature/day-trading-research
git pull --ff-only
```

`--ff-only` is correct here: history is never rewritten, so a fast-forward always exists. If it fails, the local
branch has its own commits. Stop and inspect with `git log origin/feature/day-trading-research..HEAD`; do not
force anything.

## 2. Restore and verify the research data (vault)

Every completed breakout-retest experiment uses the P1/P2 snapshots. These live in the private vault release
`protocol-v2-historical-v1`; the trust root is `scripts/research_data/vaults/protocol-v2-historical-v1.json`. Full
details are in `scripts/research_data/README.md`.

```bash
gh auth login                       # or GH_TOKEN with read-only access to Alixujaev/trade-research-data
.venv/Scripts/python -m scripts.research_data.restore --version protocol-v2-historical-v1
.venv/Scripts/python -m scripts.research_data.verify  --version protocol-v2-historical-v1   # expect: VERIFY OK
```

## 3. Verify frozen protocols and pinned artifacts (offline)

```bash
.venv/Scripts/python -m scripts.freeze_oos_protocol --verify artifacts/designs/breakout-retest-oos-v1.json --sha256 96a89af28d271f253d0c0e52fe9fe1b9e168b701177493fc0a7a1ec7a389ba7d
.venv/Scripts/python -m scripts.freeze_regime_forward_protocol --verify artifacts/designs/breakout-retest-regime-forward-v1.json --sha256 dbd755e4e10dfec34e328682aef5daaf3882979082e2c0d9b51fbd89eb65fce0
.venv/Scripts/python -m scripts.freeze_replay_design --verify artifacts/designs/replay-design-120-v1.json --sha256 ca817103ea94c55d4f9a80404f3ee86e48fbd82e5724b0aee03968513baf3005
```

Focused offline tests. **Never run the whole `tests/` directory:** legacy day-trading tests download live data (see
`artifacts/day26c/`).

```bash
.venv/Scripts/python -m pytest -q -p no:cacheprovider tests/test_oos_protocol.py tests/test_regime_forward_protocol.py tests/test_regime_dependence.py tests/test_concentration_robustness.py tests/test_portfolio_constraint.py tests/test_loss_clustering_overlap.py
```

The following tests also read the restored local snapshots. They need step 2 first:
- `tests/test_breakout_retest_baseline.py`;
- the baseline-pin checks inside the tests above.

**Line endings.** With `core.autocrlf=true`, text artifacts check out as CRLF. All pinned research hashes are
LF-normalised (`backtest.v2.forward.lf_sha256`), so they still verify. Raw byte hashes of text files can differ
between machines. That is expected; do not "fix" it.

## 4. Artifacts that are NOT in git

| Artifact | Why not in git | Where it lives | Restore | Expected hash | Who depends on it |
|---|---|---|---|---|---|
| `data/oos_cache/protocol_v2/{stage_r,stage_h,evidence}` | vendor market data, public repo | private vault `protocol-v2-historical-v1` | §2 | pinned in `scripts/research_data/vaults/protocol-v2-historical-v1.json` | all breakout-retest experiments and the reproduction checks |
| `artifacts/pilot_replay/` (26,725 files, 3,701,253,177 bytes) | 3.7 GB, vendor data; ignored by `.gitignore` | first computer only | copy the folder as is (e.g. external drive); no vault version yet | per-file manifest `docs/external-artifacts/pilot_replay-manifest.csv`; tree SHA-256 `7209e87df116ec84b0540207b59dd1cd4a78d2b800ba8b620f457c337b6a6904` | replay pipeline validation only. `artifacts/replay_analysis/*` cite its input hashes. No breakout-retest result depends on it |
| `data/oos_cache/edgar/` (3,772 files, 942,019,592 bytes) | SEC filings cache, ignored | first computer only | copy as is, or re-acquire with the PEAD tooling | `docs/external-artifacts/edgar-manifest.csv`; tree SHA-256 `20bd81cdb9ed22db272f0124fb52e2589acbfb46d2c30c0a3ef744ae7801baa0` | closed PEAD research only |
| `.env` | secrets | each machine | `.env.example` (placeholders only) | — | live scanner / acquisition, not needed for offline research |
| `paper_state/` | sealed V2-MOM paper ledger | private repo `Alixujaev/trade-research-data`, branch `paper-state` | not needed; **never open before 2026-12-09 16:15 ET** (fwd-gate2 seal) | — | paper runner only |
| `smc-scanner/`, `.superpowers/`, `.venv/`, caches | legacy leftovers / local scratch | local | not needed | — | nothing |

Verify a copied tree against its manifest (order-independent):

```bash
.venv/Scripts/python -c "import csv,hashlib,pathlib,sys;r=pathlib.Path(sys.argv[1]);m={x['path']:x['sha256'] for x in csv.DictReader(open(sys.argv[2],encoding='utf-8'))};h={p.relative_to(r).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in r.rglob('*') if p.is_file()};print('OK' if h==m else 'MISMATCH')" artifacts/pilot_replay docs/external-artifacts/pilot_replay-manifest.csv
```

## 5. Environment notes

Only `exchange_calendars==4.13.2` is pinned in `requirements.txt`. Byte-identical reproduction checks were last run
with these versions:
- Python 3.13.15;
- pandas 3.0.5, numpy 2.5.2, pyarrow 25.0.1;
- yfinance 1.6.0, alpaca-py 0.44.0;
- pytest 9.1.1.

A different pandas or numpy version can change CSV float formatting and make a byte-comparison check fail. If that
happens, install these versions before concluding that anything is wrong.

Timezone: all research data are UTC-indexed, and sessions follow XNYS. There is no local-timezone dependence.

## 6. Open research state (as of this handoff)

- **Breakout-retest decision:** `KEEP_FOR_FURTHER_VALIDATION`.
- **Historical OOS:**
  - `breakout-retest-oos-v1` is frozen, `PENDING_GOVERNANCE_APPROVAL`;
  - the feasibility audit found no eligible historical window.
- **Forward regime protocol:** `breakout-retest-regime-forward-v1` is frozen, `FROZEN_PENDING_FORWARD_DATA`. Its
  window runs 2026-11-23 .. 2030-11-26. Do not acquire any of it before the window ends.
- **Sealed V2-MOM `fwd-gate2`:** capture not before 2026-12-09 16:15 America/New_York.

## 7. Status update (2026-11-26)

Section 6 is kept unchanged as the original handoff record (the strategy spec cites its line 103). Current status:

- **Strategy:** `CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION` (`docs/specs/breakout-retest-strategy-v1.json`, owner
  instruction 2026-11-24). It supersedes `KEEP_FOR_FURTHER_VALIDATION` above.
- **OOS / forward:** `PAUSED` by owner instruction (2026-11-24). No OOS or forward data is acquired, including for
  `breakout-retest-regime-forward-v1`.
- **Live execution:** frozen contracts in `docs/specs/` (boundary, order policy, IBKR broker policy); broker-independent
  Execution Core v1 in `execution/`. IBKR adapter not implemented; `NOT_LIVE_READY`.
- **Repository boundary:** see `README.md` and `docs/active-system-boundary-v1-2026-11-26.md`.
- The V2-MOM `fwd-gate2` seal above is unchanged.
