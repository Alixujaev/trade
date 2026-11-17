"""thesis/serde.py: strict decoding of canonical thesis/outcome objects (the inverse of thesis/canonical.py).

Decoding is exact: every field must be present, no unknown field is accepted, and types must match. Canonical numbers
are floats, so integer fields (thesis_version, bars_evaluated, ignored_*) must be integral and are restored as int.
Re-encoding a decoded object reproduces the original canonical bytes, so recorded SHA-256 values stay verifiable.
"""

from __future__ import annotations

from dataclasses import fields
from datetime import date, datetime, timezone
from typing import Any

from thesis.model import (AgentInfo, Bar, Direction, Evidence, InputSnapshot, Outcome, OutcomeStatus, Prediction,
                          Thesis)


def _obj(o: Any, cls, where: str) -> dict:
    if not isinstance(o, dict):
        raise ValueError(f"{where}: expected an object")
    want = {f.name for f in fields(cls)}
    if set(o) != want:
        raise ValueError(f"{where}: fields {sorted(set(o) ^ want)} missing or unexpected")
    return o


def _str(v, where: str) -> str:
    if not isinstance(v, str):
        raise ValueError(f"{where}: expected a string")
    return v


def _opt_str(v, where: str) -> str | None:
    return None if v is None else _str(v, where)


def _num(v, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{where}: expected a number")
    return float(v)


def _opt_num(v, where: str) -> float | None:
    return None if v is None else _num(v, where)


def _int(v, where: str) -> int:
    f = _num(v, where)
    if not f.is_integer():
        raise ValueError(f"{where}: expected an integral number")
    return int(f)


def _bool(v, where: str) -> bool:
    if not isinstance(v, bool):
        raise ValueError(f"{where}: expected a boolean")
    return v


def _dt(v, where: str) -> datetime:
    s = _str(v, where)
    try:
        d = datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError as exc:
        raise ValueError(f"{where}: expected a canonical UTC timestamp") from exc
    return d.replace(tzinfo=timezone.utc)


def _opt_dt(v, where: str) -> datetime | None:
    return None if v is None else _dt(v, where)


def _date(v, where: str) -> date:
    try:
        return date.fromisoformat(_str(v, where))
    except ValueError as exc:
        raise ValueError(f"{where}: expected an ISO date") from exc


def _opt_date(v, where: str) -> date | None:
    return None if v is None else _date(v, where)


def _list(v, where: str) -> list:
    if not isinstance(v, list):
        raise ValueError(f"{where}: expected an array")
    return v


def bar_from_obj(o: Any, where: str = "bar") -> Bar:
    o = _obj(o, Bar, where)
    return Bar(_date(o["session"], f"{where}.session"), *(_num(o[k], f"{where}.{k}") for k in
                                                         ("open", "high", "low", "close", "volume")))


def thesis_from_obj(o: Any) -> Thesis:
    o = _obj(o, Thesis, "thesis")
    s = _obj(o["snapshot"], InputSnapshot, "thesis.snapshot")
    snapshot = InputSnapshot(
        ticker=_str(s["ticker"], "snapshot.ticker"), timeframe=_str(s["timeframe"], "snapshot.timeframe"),
        source=_str(s["source"], "snapshot.source"), adjustment=_str(s["adjustment"], "snapshot.adjustment"),
        data_as_of=_dt(s["data_as_of"], "snapshot.data_as_of"),
        bars=tuple(bar_from_obj(b, f"snapshot.bars[{i}]") for i, b in enumerate(_list(s["bars"], "snapshot.bars"))))
    evidence = []
    for i, e in enumerate(_list(o["evidence"], "thesis.evidence")):
        w = f"evidence[{i}]"
        e = _obj(e, Evidence, w)
        v = e["value"]
        if not isinstance(v, (str, bool, int, float)):
            raise ValueError(f"{w}.value: expected a string, boolean or number")
        evidence.append(Evidence(kind=_str(e["kind"], f"{w}.kind"), name=_str(e["name"], f"{w}.name"),
                                 value=v if isinstance(v, (str, bool)) else float(v),
                                 source=_str(e["source"], f"{w}.source"), as_of=_dt(e["as_of"], f"{w}.as_of"),
                                 note=_str(e["note"], f"{w}.note")))
    p = _obj(o["prediction"], Prediction, "thesis.prediction")
    try:
        direction = Direction(_str(p["direction"], "prediction.direction"))
    except ValueError as exc:
        raise ValueError(f"prediction.direction: unsupported value {p['direction']!r}") from exc
    prediction = Prediction(
        direction=direction, entry_reference=_num(p["entry_reference"], "prediction.entry_reference"),
        invalidation=_num(p["invalidation"], "prediction.invalidation"), target=_num(p["target"], "prediction.target"),
        expected_rr=_num(p["expected_rr"], "prediction.expected_rr"),
        confidence=_opt_num(p["confidence"], "prediction.confidence"),
        rationale=_str(p["rationale"], "prediction.rationale"),
        failure_condition=_str(p["failure_condition"], "prediction.failure_condition"))
    a = _obj(o["agent"], AgentInfo, "thesis.agent")
    agent = AgentInfo(name=_str(a["name"], "agent.name"), version=_str(a["version"], "agent.version"),
                      model=_opt_str(a["model"], "agent.model"))
    return Thesis(
        thesis_id=_str(o["thesis_id"], "thesis_id"), schema_version=_str(o["schema_version"], "schema_version"),
        thesis_version=_int(o["thesis_version"], "thesis_version"), ticker=_str(o["ticker"], "ticker"),
        asset_type=_str(o["asset_type"], "asset_type"), timeframe=_str(o["timeframe"], "timeframe"),
        created_at=_dt(o["created_at"], "created_at"), expires_at=_dt(o["expires_at"], "expires_at"),
        snapshot=snapshot, evidence=tuple(evidence), prediction=prediction, agent=agent)


def outcome_from_obj(o: Any) -> Outcome:
    o = _obj(o, Outcome, "outcome")
    try:
        status = OutcomeStatus(_str(o["status"], "outcome.status"))
    except ValueError as exc:
        raise ValueError(f"outcome.status: unsupported value {o['status']!r}") from exc
    return Outcome(
        thesis_id=_str(o["thesis_id"], "outcome.thesis_id"), thesis_sha256=_str(o["thesis_sha256"], "outcome.thesis_sha256"),
        status=status, reason=_str(o["reason"], "outcome.reason"),
        resolving_session=_opt_date(o["resolving_session"], "outcome.resolving_session"),
        resolving_bar_open_utc=_opt_dt(o["resolving_bar_open_utc"], "outcome.resolving_bar_open_utc"),
        resolving_bar_close_utc=_opt_dt(o["resolving_bar_close_utc"], "outcome.resolving_bar_close_utc"),
        exit_price=_opt_num(o["exit_price"], "outcome.exit_price"),
        realized_r=_opt_num(o["realized_r"], "outcome.realized_r"),
        realized_return=_opt_num(o["realized_return"], "outcome.realized_return"),
        gap_open=_bool(o["gap_open"], "outcome.gap_open"),
        mfe_r=_opt_num(o["mfe_r"], "outcome.mfe_r"), mae_r=_opt_num(o["mae_r"], "outcome.mae_r"),
        bars_evaluated=_int(o["bars_evaluated"], "outcome.bars_evaluated"),
        missing_sessions=tuple(_date(d, "outcome.missing_sessions") for d in
                               _list(o["missing_sessions"], "outcome.missing_sessions")),
        ignored_before=_int(o["ignored_before"], "outcome.ignored_before"),
        ignored_after=_int(o["ignored_after"], "outcome.ignored_after"),
        resolver_version=_str(o["resolver_version"], "outcome.resolver_version"))
