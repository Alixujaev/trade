"""tests/test_manifest_price_basis.py: manifest schema 1.1 (price basis declared in the experiment identity).

Synthetic manifests only; the compatibility test additionally reads the local, untracked historical pilot outputs
(read-only, skipped when absent). No network.
"""

from __future__ import annotations

from dataclasses import fields, replace
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from data.alpaca_corporate_actions import SOURCE as CA_SOURCE
from thesis.batch import (MANIFEST_SCHEMA_VERSION, MANIFEST_SCHEMA_VERSION_V11, ExperimentManifest,
                          ExperimentManifestV11, ManifestError, build_manifest, load_manifest, manifest_from_obj,
                          manifest_sha256, run_batch, validate_manifest, write_manifest)
from thesis.canonical import canonical_bytes
from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
ROOT = Path(__file__).resolve().parent.parent
BASE = dict(experiment_id="9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d", universe=("MSFT", "AAPL"),
            market_times=(datetime(2024, 5, 1, 17, 0, tzinfo=NY),), horizon_sessions=10,
            data_source="alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw",
            history_start=date(2023, 1, 3), created_at=datetime(2026, 11, 17, 0, 0, tzinfo=UTC))
SPLIT = dict(adjustment_basis=SPLIT_ADJUSTED_AS_OF_MARKET_TIME, corporate_action_source=CA_SOURCE,
             corporate_action_data_quality="complete")


def v11(**over):
    return build_manifest(**{**BASE, **SPLIT, **over})


# ------------------------------------------------------------------ 1–3: explicit fields

def test_1_2_3_manifest_declares_price_basis_and_provenance():
    m = v11()
    assert isinstance(m, ExperimentManifestV11) and m.schema_version == MANIFEST_SCHEMA_VERSION_V11
    assert m.adjustment_basis == "split_adjusted_as_of_market_time"
    assert m.corporate_action_source == "alpaca:v1/corporate-actions;data_quality=complete"   # pipeline's exact id
    assert m.corporate_action_data_quality == "complete"                  # acquisition/v2 CA_DATA_QUALITY value
    obj = json.loads(canonical_bytes(m))
    assert obj["adjustment_basis"] == SPLIT_ADJUSTED_AS_OF_MARKET_TIME and obj["corporate_action_source"] == CA_SOURCE
    assert obj["corporate_action_data_quality"] == "complete"


def test_validation_of_the_price_basis():
    with pytest.raises(ManifestError, match="adjustment_basis"):
        v11(adjustment_basis="fully_adjusted")
    with pytest.raises(ManifestError, match="corporate_action_data_quality"):
        v11(corporate_action_data_quality="best")
    with pytest.raises(ManifestError, match="does not carry the declared data_quality"):
        v11(corporate_action_data_quality="all")                          # source says complete
    with pytest.raises(ManifestError, match="corporate_action_source is required"):
        v11(corporate_action_source=" ")
    with pytest.raises(ManifestError, match="raw"):
        v11(adjustment_basis="raw")                                       # raw cannot name corporate actions
    raw = v11(adjustment_basis="raw", corporate_action_source=None, corporate_action_data_quality=None)
    assert isinstance(raw, ExperimentManifestV11) and raw.adjustment_basis == "raw"
    with pytest.raises(ManifestError, match="schema_version"):
        validate_manifest(replace(v11(), schema_version=MANIFEST_SCHEMA_VERSION))


# ------------------------------------------------------------------ 4–8: hashing and determinism

def test_4_new_fields_participate_in_the_hash():
    m = v11()
    names = {f.name for f in fields(m)}
    assert {"adjustment_basis", "corporate_action_source", "corporate_action_data_quality"} <= names
    assert manifest_sha256(m) == hashlib.sha256(canonical_bytes(m)).hexdigest()


def test_5_adjustment_basis_changes_hash():
    raw = v11(adjustment_basis="raw", corporate_action_source=None, corporate_action_data_quality=None)
    assert manifest_sha256(raw) != manifest_sha256(v11())


def test_6_corporate_action_source_changes_hash():
    other = v11(corporate_action_source="another-ca-pipeline;data_quality=complete")
    assert manifest_sha256(other) != manifest_sha256(v11())


def test_7_corporate_action_data_quality_changes_hash():
    a = v11(corporate_action_source="ca;data_quality=all;data_quality=complete", corporate_action_data_quality="complete")
    b = v11(corporate_action_source="ca;data_quality=all;data_quality=complete", corporate_action_data_quality="all")
    assert manifest_sha256(a) != manifest_sha256(b)                       # only the quality differs


def test_8_canonical_serialization_is_deterministic(tmp_path):
    a, b = v11(), v11(universe=("AAPL", "MSFT"))                          # input order is normalized
    assert canonical_bytes(a) == canonical_bytes(b) and manifest_sha256(a) == manifest_sha256(b)
    sha = write_manifest(a, tmp_path / "m.json")
    assert sha == manifest_sha256(a)
    loaded = load_manifest(tmp_path / "m.json", sha)
    assert loaded == a and isinstance(loaded, ExperimentManifestV11)


# ------------------------------------------------------------------ 9: compatibility

def test_9_v10_unchanged_when_no_basis_is_declared():
    m = build_manifest(**BASE)
    assert type(m) is ExperimentManifest and m.schema_version == MANIFEST_SCHEMA_VERSION
    data = canonical_bytes(m)
    assert b"adjustment_basis" not in data and b"corporate_action" not in data   # 1.0 bytes as before
    assert manifest_from_obj(json.loads(data)) == m
    with pytest.raises(ValueError, match="fields"):
        manifest_from_obj({**json.loads(data), "adjustment_basis": "raw"})        # 1.0 cannot carry 1.1 fields
    with pytest.raises(ValueError, match="fields"):
        manifest_from_obj({**json.loads(canonical_bytes(v11())), "corporate_action_source": None} | {"x": 1})


HISTORICAL = sorted((ROOT / "artifacts" / "pilot_replay").glob("pilot_20261116T*"))
PRE_V11 = {"pilot_20261116T222713Z", "pilot_20261116T224056Z", "pilot_20261116T232036Z"}


@pytest.mark.skipif(not HISTORICAL, reason="local historical pilot outputs not present")
def test_9_historical_pilot_manifests_and_bundles_still_verify():
    from thesis.artifacts import ArtifactStore, verify_replay_bundle
    from thesis.journal import ThesisJournal
    for d in HISTORICAL:
        sha = json.loads((d / "pilot_report.json").read_bytes())["manifest_sha256"]
        m = load_manifest(d / "manifest.json", sha)                      # read-only; verifies bytes + hash
        if d.name in PRE_V11:                                            # written before schema 1.1 existed
            assert type(m) is ExperimentManifest and m.schema_version == MANIFEST_SCHEMA_VERSION
        else:                                                            # later pilots: class must match schema
            assert (type(m) is ExperimentManifestV11) == (m.schema_version == MANIFEST_SCHEMA_VERSION_V11)
        if (d / "batch" / "journal.jsonl").exists():
            st, js = ArtifactStore(d / "batch" / "artifacts"), ThesisJournal(d / "batch" / "journal.jsonl").replay()
            b = verify_replay_bundle(st, js, js.theses[0].record.thesis.thesis_id)
            assert b.thesis_sha256 == js.theses[0].record.sha256


def test_9_run_batch_refuses_a_basis_that_does_not_match_the_inputs(tmp_path):
    from tests.test_replay_batch import inputs as raw_inputs
    from tests.test_replay_batch import manifest as raw_manifest
    base = raw_manifest(universe=("EXP",), market_times=(datetime(2024, 5, 1, 16, 0, tzinfo=NY),))
    kw = {f.name: getattr(base, f.name) for f in fields(base) if f.name not in ("schema_version", "purpose",
          "replay_mode", "historical_data_mode", "expiry_rule", "fixture_rule")}
    split = build_manifest(**kw, **SPLIT)
    sha = write_manifest(split, tmp_path / "m.json")
    with pytest.raises(ManifestError, match="split inputs do not match"):
        run_batch(manifest_path=tmp_path / "m.json", expected_manifest_sha256=sha, out_dir=tmp_path / "out",
                  inputs=raw_inputs(), research_clock=lambda: datetime(2026, 11, 17, 1, tzinfo=UTC))
    assert not (tmp_path / "out" / "journal.jsonl").exists()             # refused before anything ran


# ------------------------------------------------------------------ 10: no credentials in the manifest

def test_10_no_credentials_in_manifest(monkeypatch, tmp_path):
    key, secret = "PKMANIFESTKEY000001", "manifest-secret-0002"
    monkeypatch.setenv("ALPACA_API_KEY", key)
    monkeypatch.setenv("ALPACA_SECRET_KEY", secret)
    from scripts.pilot_replay_alpaca import _secret_leaks, pilot_manifest
    m = pilot_manifest(experiment_id=BASE["experiment_id"], created_at=BASE["created_at"])
    assert isinstance(m, ExperimentManifestV11)
    write_manifest(m, tmp_path / "manifest.json")
    data = (tmp_path / "manifest.json").read_bytes()
    assert key.encode() not in data and secret.encode() not in data
    assert _secret_leaks(tmp_path, (key, secret)) == []
    assert set(json.loads(data)) == {f.name for f in fields(ExperimentManifestV11)}   # configuration fields only
