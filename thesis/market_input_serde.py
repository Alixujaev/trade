"""thesis/market_input_serde.py: strict decoding of a canonical MarketInputSnapshot (inverse of thesis/canonical.py).

Same rules as thesis/serde.py: every field present, no unknown field, exact types; canonical floats are restored as
int where the model is integral (LevelValue.touch_count). Re-encoding the result reproduces the original canonical
bytes, so the snapshot's SHA-256 stays verifiable. The schema itself is unchanged.
"""

from __future__ import annotations

from typing import Any

from thesis.market_input import (ContextBlock, DataQuality, FundamentalBlock, FundamentalEvent, LevelBlock, LevelValue,
                                 MarketInputSnapshot, PriceSeries, ShariaEvidence, SnapshotBar, TechnicalValue)
from thesis.serde import (_date, _dt, _int, _list, _num, _obj, _opt_date, _opt_str, _str, bar_from_obj)


def _quality(v, where: str) -> DataQuality:
    try:
        return DataQuality(_str(v, where))
    except ValueError as exc:
        raise ValueError(f"{where}: unknown data quality {v!r}") from exc


def _params(v, where: str) -> tuple[tuple[str, float], ...]:
    out = []
    for i, p in enumerate(_list(v, where)):
        if not isinstance(p, list) or len(p) != 2:
            raise ValueError(f"{where}[{i}]: expected a [name, value] pair")
        out.append((_str(p[0], f"{where}[{i}].name"), _num(p[1], f"{where}[{i}].value")))
    return tuple(out)


def price_series_from_obj(o: Any, where: str = "price") -> PriceSeries:
    o = _obj(o, PriceSeries, where)
    bars = []
    for i, b in enumerate(_list(o["bars"], f"{where}.bars")):
        b = _obj(b, SnapshotBar, f"{where}.bars[{i}]")
        bars.append(SnapshotBar(bar_from_obj(b["bar"], f"{where}.bars[{i}].bar"), _dt(b["close_utc"], f"{where}.close_utc")))
    return PriceSeries(
        symbol=_str(o["symbol"], f"{where}.symbol"), timeframe=_str(o["timeframe"], f"{where}.timeframe"),
        source=_str(o["source"], f"{where}.source"), adjustment=_str(o["adjustment"], f"{where}.adjustment"),
        fetched_at=_dt(o["fetched_at"], f"{where}.fetched_at"),
        coverage_start=_date(o["coverage_start"], f"{where}.coverage_start"),
        coverage_end=_date(o["coverage_end"], f"{where}.coverage_end"), bars=tuple(bars),
        missing_sessions=tuple(_date(d, f"{where}.missing_sessions") for d in
                               _list(o["missing_sessions"], f"{where}.missing_sessions")),
        quality=_quality(o["quality"], f"{where}.quality"))


def _technical(o: Any, where: str) -> TechnicalValue:
    o = _obj(o, TechnicalValue, where)
    v = o["value"]
    if v is not None and not isinstance(v, str):
        v = _num(v, f"{where}.value")
    return TechnicalValue(
        subject=_str(o["subject"], f"{where}.subject"), name=_str(o["name"], f"{where}.name"),
        params=_params(o["params"], f"{where}.params"), timeframe=_str(o["timeframe"], f"{where}.timeframe"),
        as_of_session=_date(o["as_of_session"], f"{where}.as_of_session"),
        available_at=_dt(o["available_at"], f"{where}.available_at"), value=v,
        quality=_quality(o["quality"], f"{where}.quality"), method=_str(o["method"], f"{where}.method"),
        method_sha256=_str(o["method_sha256"], f"{where}.method_sha256"))


def _levels(o: Any) -> LevelBlock:
    o = _obj(o, LevelBlock, "levels")
    levels = []
    for i, lv in enumerate(_list(o["levels"], "levels.levels")):
        w = f"levels.levels[{i}]"
        lv = _obj(lv, LevelValue, w)
        levels.append(LevelValue(
            level_type=_str(lv["level_type"], f"{w}.level_type"), bottom=_num(lv["bottom"], f"{w}.bottom"),
            top=_num(lv["top"], f"{w}.top"), touch_count=_int(lv["touch_count"], f"{w}.touch_count"),
            strength=_num(lv["strength"], f"{w}.strength"),
            confirmed_session=_date(lv["confirmed_session"], f"{w}.confirmed_session"),
            available_at=_dt(lv["available_at"], f"{w}.available_at")))
    return LevelBlock(
        subject=_str(o["subject"], "levels.subject"), quality=_quality(o["quality"], "levels.quality"),
        as_of_session=_date(o["as_of_session"], "levels.as_of_session"),
        available_at=_dt(o["available_at"], "levels.available_at"), levels=tuple(levels),
        params=_params(o["params"], "levels.params"), method=_str(o["method"], "levels.method"),
        method_sha256=_str(o["method_sha256"], "levels.method_sha256"))


def _context(o: Any, where: str) -> ContextBlock:
    o = _obj(o, ContextBlock, where)
    return ContextBlock(
        quality=_quality(o["quality"], f"{where}.quality"),
        series=tuple(price_series_from_obj(s, f"{where}.series[{i}]")
                     for i, s in enumerate(_list(o["series"], f"{where}.series"))),
        reason=_str(o["reason"], f"{where}.reason"))


def _fundamentals(o: Any) -> FundamentalBlock:
    o = _obj(o, FundamentalBlock, "fundamentals")
    events = []
    for i, ev in enumerate(_list(o["events"], "fundamentals.events")):
        w = f"fundamentals.events[{i}]"
        ev = _obj(ev, FundamentalEvent, w)
        events.append(FundamentalEvent(
            kind=_str(ev["kind"], f"{w}.kind"), accession=_str(ev["accession"], f"{w}.accession"),
            form=_str(ev["form"], f"{w}.form"), filing_date=_date(ev["filing_date"], f"{w}.filing_date"),
            available_at=_dt(ev["available_at"], f"{w}.available_at"),
            retrieved_at=_dt(ev["retrieved_at"], f"{w}.retrieved_at"), source=_str(ev["source"], f"{w}.source"),
            source_ref=_str(ev["source_ref"], f"{w}.source_ref")))
    return FundamentalBlock(
        quality=_quality(o["quality"], "fundamentals.quality"), events=tuple(events),
        unavailable_fields=tuple(_str(x, "fundamentals.unavailable_fields") for x in
                                 _list(o["unavailable_fields"], "fundamentals.unavailable_fields")),
        reason=_str(o["reason"], "fundamentals.reason"))


def _sharia(o: Any) -> ShariaEvidence:
    o = _obj(o, ShariaEvidence, "sharia")
    return ShariaEvidence(
        status=_str(o["status"], "sharia.status"), reason=_str(o["reason"], "sharia.reason"),
        decided_for=_date(o["decided_for"], "sharia.decided_for"),
        methodology=_opt_str(o["methodology"], "sharia.methodology"), source=_opt_str(o["source"], "sharia.source"),
        source_ref=_opt_str(o["source_ref"], "sharia.source_ref"),
        source_date=_opt_date(o["source_date"], "sharia.source_date"),
        valid_from=_opt_date(o["valid_from"], "sharia.valid_from"),
        valid_until=_opt_date(o["valid_until"], "sharia.valid_until"),
        reviewed_on=_opt_date(o["reviewed_on"], "sharia.reviewed_on"),
        registry_source=_opt_str(o["registry_source"], "sharia.registry_source"),
        registry_sha256=_opt_str(o["registry_sha256"], "sharia.registry_sha256"))


def market_input_from_obj(o: Any) -> MarketInputSnapshot:
    o = _obj(o, MarketInputSnapshot, "snapshot")
    return MarketInputSnapshot(
        snapshot_id=_str(o["snapshot_id"], "snapshot_id"), schema_version=_str(o["schema_version"], "schema_version"),
        ticker=_str(o["ticker"], "ticker"), asset_type=_str(o["asset_type"], "asset_type"),
        created_at=_dt(o["created_at"], "created_at"), data_as_of=_dt(o["data_as_of"], "data_as_of"),
        price=price_series_from_obj(o["price"]),
        technical=tuple(_technical(t, f"technical[{i}]") for i, t in enumerate(_list(o["technical"], "technical"))),
        levels=_levels(o["levels"]), market_context=_context(o["market_context"], "market_context"),
        sector_context=_context(o["sector_context"], "sector_context"), fundamentals=_fundamentals(o["fundamentals"]),
        sharia=_sharia(o["sharia"]))
