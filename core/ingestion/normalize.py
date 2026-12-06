"""Normalize raw NASA DONKI payloads into typed internal models with explicit nulls. OWNER: Person A."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.contracts.common import UTCDatetime

AsOfBasis = Literal["submission_time", "fallback_lag"]


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "n/a", "na"}:
        return None
    return text


def _clean_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _clean_str(value)
    if text is None:
        return None
    return float(text)


def _clean_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = _clean_str(value)
    if text is None:
        return None
    return int(float(text))


def _clean_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = _clean_str(value)
    if text is None:
        return None
    if text.lower() in {"true", "1", "yes"}:
        return True
    if text.lower() in {"false", "0", "no"}:
        return False
    return None


def _parse_dt(value: Any) -> datetime | None:
    text = _clean_str(value)
    if text is None:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_linked_ids(raw: dict[str, Any]) -> list[str]:
    items = raw.get("linkedEvents") or []
    ids: list[str] = []
    for item in items:
        if isinstance(item, dict):
            aid = _clean_str(item.get("activityID"))
            if aid is not None:
                ids.append(aid)
    return sorted(set(ids))


def _extract_instruments(raw: dict[str, Any]) -> list[str]:
    items = raw.get("instruments") or []
    names: list[str] = []
    for item in items:
        if isinstance(item, dict):
            name = _clean_str(item.get("displayName"))
            if name is not None:
                names.append(name)
    return sorted(set(names))


class _InternalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CME(_InternalModel):
    activity_id: str
    catalog: str | None = None
    start_time: UTCDatetime
    source_location: str | None = None
    active_region_num: int | None = None
    note: str | None = None
    link: str | None = None
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    linked_events: list[str] = Field(default_factory=list)


class EnlilSimulation(_InternalModel):
    model_completion_time: UTCDatetime | None = None
    au: float | None = None
    estimated_shock_arrival_time: UTCDatetime | None = None
    estimated_duration: float | None = None
    rmin_par: float | None = None
    kp_18: int | None = None
    kp_90: int | None = None
    kp_135: int | None = None
    kp_180: int | None = None
    is_earth_associated: bool | None = None
    is_earth_gb: bool | None = None
    is_earth_minor_impact: bool | None = None
    link: str | None = None
    impact_list: list[dict[str, Any]] = Field(default_factory=list)


class CMEAnalysis(_InternalModel):
    associated_cme_id: str | None = None
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    time21_5: UTCDatetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    half_angle: float | None = None
    speed: float | None = None
    type: str | None = None
    is_most_accurate: bool | None = None
    level_of_data: int | None = None
    catalog: str | None = None
    note: str | None = None
    link: str | None = None
    enlil_list: list[EnlilSimulation] = Field(default_factory=list)


class IPS(_InternalModel):
    activity_id: str
    catalog: str | None = None
    location: str | None = None
    event_time: UTCDatetime
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    instruments: list[str] = Field(default_factory=list)
    linked_events: list[str] = Field(default_factory=list)
    link: str | None = None


class FLR(_InternalModel):
    flr_id: str
    begin_time: UTCDatetime
    peak_time: UTCDatetime | None = None
    end_time: UTCDatetime | None = None
    class_type: str | None = None
    source_location: str | None = None
    active_region_num: int | None = None
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    instruments: list[str] = Field(default_factory=list)
    linked_events: list[str] = Field(default_factory=list)
    note: str | None = None
    link: str | None = None


class KpIndex(_InternalModel):
    observed_time: UTCDatetime
    kp_index: float
    source: str | None = None


class GST(_InternalModel):
    gst_id: str
    start_time: UTCDatetime
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    all_kp_index: list[KpIndex] = Field(default_factory=list)
    linked_events: list[str] = Field(default_factory=list)
    link: str | None = None


class SEP(_InternalModel):
    sep_id: str
    event_time: UTCDatetime
    submission_time: UTCDatetime | None = None
    as_of_basis: AsOfBasis
    instruments: list[str] = Field(default_factory=list)
    linked_events: list[str] = Field(default_factory=list)
    link: str | None = None


class NormalizedDataset(_InternalModel):
    cmes: list[CME] | None = Field(default_factory=list)
    cme_analyses: list[CMEAnalysis] | None = Field(default_factory=list)
    ips: list[IPS] | None = Field(default_factory=list)
    flares: list[FLR] | None = Field(default_factory=list)
    storms: list[GST] | None = Field(default_factory=list)
    seps: list[SEP] | None = Field(default_factory=list)
    fetch_status: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


def _as_of_basis(submission_time: datetime | None) -> AsOfBasis:
    return "submission_time" if submission_time is not None else "fallback_lag"


def normalize_cme(raw: dict[str, Any]) -> tuple[CME, list[CMEAnalysis]]:
    """Normalize one DONKI /CME record and extract all nested CMEAnalysis records."""
    activity_id = _clean_str(raw.get("activityID"))
    start_time = _parse_dt(raw.get("startTime"))
    if activity_id is None or start_time is None:
        raise ValueError("DONKI CME record missing required activityID or startTime")

    submission_time = _parse_dt(raw.get("submissionTime"))
    cme = CME(
        activity_id=activity_id,
        catalog=_clean_str(raw.get("catalog")),
        start_time=start_time,
        source_location=_clean_str(raw.get("sourceLocation")),
        active_region_num=_clean_int(raw.get("activeRegionNum")),
        note=_clean_str(raw.get("note")),
        link=_clean_str(raw.get("link")),
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        linked_events=_extract_linked_ids(raw),
    )
    analyses: list[CMEAnalysis] = []
    for item in raw.get("cmeAnalyses") or []:
        if isinstance(item, dict):
            analyses.append(normalize_cme_analysis(item, parent_cme_id=activity_id))
    return cme, analyses


def normalize_enlil(raw: dict[str, Any]) -> EnlilSimulation:
    """Normalize one DONKI ``enlilList`` entry with explicit nulls."""
    impact_raw = raw.get("impactList") or []
    impact_list = [i for i in impact_raw if isinstance(i, dict)]
    est_arrival = _parse_dt(raw.get("estimatedShockArrivalTime"))
    is_earth_gb = _clean_bool(raw.get("isEarthGB"))
    is_earth_minor = _clean_bool(raw.get("isEarthMinorImpact"))
    explicit_earth = _clean_bool(raw.get("isEarthAssociated"))
    if explicit_earth is not None:
        is_earth_associated: bool | None = explicit_earth
    else:
        earth_in_impact = any(
            (loc := _clean_str(i.get("location"))) is not None and loc.lower() == "earth"
            for i in impact_list
        )
        if est_arrival is not None or is_earth_gb is True or is_earth_minor is True or earth_in_impact:
            is_earth_associated = True
        elif is_earth_gb is False and is_earth_minor is False and est_arrival is None:
            is_earth_associated = False
        else:
            is_earth_associated = None

    rmin_val = raw.get("rmin_re") if raw.get("rmin_re") is not None else raw.get("rmin_par")
    return EnlilSimulation(
        model_completion_time=_parse_dt(raw.get("modelCompletionTime")),
        au=_clean_float(raw.get("au")),
        estimated_shock_arrival_time=est_arrival,
        estimated_duration=_clean_float(raw.get("estimatedDuration")),
        rmin_par=_clean_float(rmin_val),
        kp_18=_clean_int(raw.get("kp_18")),
        kp_90=_clean_int(raw.get("kp_90")),
        kp_135=_clean_int(raw.get("kp_135")),
        kp_180=_clean_int(raw.get("kp_180")),
        is_earth_associated=is_earth_associated,
        is_earth_gb=is_earth_gb,
        is_earth_minor_impact=is_earth_minor,
        link=_clean_str(raw.get("link")),
        impact_list=impact_list,
    )


def normalize_cme_analysis(raw: dict[str, Any], parent_cme_id: str | None = None) -> CMEAnalysis:
    """Normalize one DONKI CMEAnalysis record, preserving its submissionTime."""
    associated_id = (
        _clean_str(raw.get("associatedCMEID"))
        or _clean_str(raw.get("activityID"))
        or parent_cme_id
    )
    submission_time = _parse_dt(raw.get("submissionTime"))
    enlil_list = sorted(
        (normalize_enlil(e) for e in (raw.get("enlilList") or []) if isinstance(e, dict)),
        key=lambda e: e.model_completion_time or datetime.min.replace(tzinfo=timezone.utc),
    )
    return CMEAnalysis(
        associated_cme_id=associated_id,
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        time21_5=_parse_dt(raw.get("time21_5")),
        latitude=_clean_float(raw.get("latitude")),
        longitude=_clean_float(raw.get("longitude")),
        half_angle=_clean_float(raw.get("halfAngle")),
        speed=_clean_float(raw.get("speed")),
        type=_clean_str(raw.get("type")),
        is_most_accurate=_clean_bool(raw.get("isMostAccurate")),
        level_of_data=_clean_int(raw.get("levelOfData")),
        catalog=_clean_str(raw.get("catalog")),
        note=_clean_str(raw.get("note")),
        link=_clean_str(raw.get("link")),
        enlil_list=enlil_list,
    )


def normalize_ips(raw: dict[str, Any]) -> IPS:
    activity_id = _clean_str(raw.get("activityID"))
    event_time = _parse_dt(raw.get("eventTime"))
    if activity_id is None or event_time is None:
        raise ValueError("DONKI IPS record missing required activityID or eventTime")
    submission_time = _parse_dt(raw.get("submissionTime"))
    return IPS(
        activity_id=activity_id,
        catalog=_clean_str(raw.get("catalog")),
        location=_clean_str(raw.get("location")),
        event_time=event_time,
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        instruments=_extract_instruments(raw),
        linked_events=_extract_linked_ids(raw),
        link=_clean_str(raw.get("link") or raw.get("activityLink")),
    )


def normalize_flr(raw: dict[str, Any]) -> FLR:
    flr_id = _clean_str(raw.get("flrID"))
    begin_time = _parse_dt(raw.get("beginTime"))
    if flr_id is None or begin_time is None:
        raise ValueError("DONKI FLR record missing required flrID or beginTime")
    submission_time = _parse_dt(raw.get("submissionTime"))
    return FLR(
        flr_id=flr_id,
        begin_time=begin_time,
        peak_time=_parse_dt(raw.get("peakTime")),
        end_time=_parse_dt(raw.get("endTime")),
        class_type=_clean_str(raw.get("classType")),
        source_location=_clean_str(raw.get("sourceLocation")),
        active_region_num=_clean_int(raw.get("activeRegionNum")),
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        instruments=_extract_instruments(raw),
        linked_events=_extract_linked_ids(raw),
        note=_clean_str(raw.get("note")),
        link=_clean_str(raw.get("link")),
    )


def normalize_gst(raw: dict[str, Any]) -> GST:
    gst_id = _clean_str(raw.get("gstID"))
    start_time = _parse_dt(raw.get("startTime"))
    if gst_id is None or start_time is None:
        raise ValueError("DONKI GST record missing required gstID or startTime")
    kps: list[KpIndex] = []
    for item in raw.get("allKpIndex") or []:
        if not isinstance(item, dict):
            continue
        obs = _parse_dt(item.get("observedTime"))
        val = _clean_float(item.get("kpIndex"))
        if obs is not None and val is not None:
            kps.append(KpIndex(observed_time=obs, kp_index=val, source=_clean_str(item.get("source"))))
    kps.sort(key=lambda k: k.observed_time)
    submission_time = _parse_dt(raw.get("submissionTime"))
    return GST(
        gst_id=gst_id,
        start_time=start_time,
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        all_kp_index=kps,
        linked_events=_extract_linked_ids(raw),
        link=_clean_str(raw.get("link")),
    )


def normalize_sep(raw: dict[str, Any]) -> SEP:
    sep_id = _clean_str(raw.get("sepID"))
    event_time = _parse_dt(raw.get("eventTime"))
    if sep_id is None or event_time is None:
        raise ValueError("DONKI SEP record missing required sepID or eventTime")
    submission_time = _parse_dt(raw.get("submissionTime"))
    return SEP(
        sep_id=sep_id,
        event_time=event_time,
        submission_time=submission_time,
        as_of_basis=_as_of_basis(submission_time),
        instruments=_extract_instruments(raw),
        linked_events=_extract_linked_ids(raw),
        link=_clean_str(raw.get("link")),
    )


def normalize_payloads(
    by_endpoint: dict[str, list[dict[str, Any]] | None],
    fetch_status: dict[str, str] | None = None,
) -> NormalizedDataset:
    """Normalize and deterministically deduplicate/sort payloads across all DONKI endpoints."""
    cmes_by_id: dict[str, CME] = {}
    analyses_by_key: dict[tuple[Any, ...], CMEAnalysis] = {}
    ips_by_id: dict[str, IPS] = {}
    flares_by_id: dict[str, FLR] = {}
    storms_by_id: dict[str, GST] = {}
    seps_by_id: dict[str, SEP] = {}

    cme_raw = by_endpoint.get("CME")
    if cme_raw is not None:
        for raw in cme_raw:
            cme, nested = normalize_cme(raw)
            cmes_by_id[cme.activity_id] = cme
            for a in nested:
                analyses_by_key[_analysis_key(a)] = a

    analysis_raw = by_endpoint.get("CMEAnalysis")
    if analysis_raw is not None:
        for raw in analysis_raw:
            a = normalize_cme_analysis(raw)
            analyses_by_key[_analysis_key(a)] = a

    ips_raw = by_endpoint.get("IPS")
    if ips_raw is not None:
        for raw in ips_raw:
            item = normalize_ips(raw)
            ips_by_id[item.activity_id] = item

    flr_raw = by_endpoint.get("FLR")
    if flr_raw is not None:
        for raw in flr_raw:
            item = normalize_flr(raw)
            flares_by_id[item.flr_id] = item

    gst_raw = by_endpoint.get("GST")
    if gst_raw is not None:
        for raw in gst_raw:
            item = normalize_gst(raw)
            storms_by_id[item.gst_id] = item

    sep_raw = by_endpoint.get("SEP")
    if sep_raw is not None:
        for raw in sep_raw:
            item = normalize_sep(raw)
            seps_by_id[item.sep_id] = item

    status = dict(fetch_status or {})
    for ep in ("CME", "CMEAnalysis", "IPS", "FLR", "GST", "SEP"):
        if ep not in status:
            status[ep] = "unavailable" if (ep in by_endpoint and by_endpoint[ep] is None) else "ok"

    cme_list = (
        None
        if ("CME" in by_endpoint and cme_raw is None)
        else sorted(cmes_by_id.values(), key=lambda x: (x.start_time, x.activity_id))
    )
    analysis_list = (
        None
        if ("CMEAnalysis" in by_endpoint and analysis_raw is None and not analyses_by_key)
        else sorted(
            analyses_by_key.values(),
            key=lambda x: (
                x.submission_time or x.time21_5 or datetime.min.replace(tzinfo=timezone.utc),
                x.associated_cme_id or "",
                x.speed or -1.0,
            ),
        )
    )
    ips_list = (
        None
        if ("IPS" in by_endpoint and ips_raw is None)
        else sorted(ips_by_id.values(), key=lambda x: (x.event_time, x.activity_id))
    )
    flr_list = (
        None
        if ("FLR" in by_endpoint and flr_raw is None)
        else sorted(flares_by_id.values(), key=lambda x: (x.begin_time, x.flr_id))
    )
    gst_list = (
        None
        if ("GST" in by_endpoint and gst_raw is None)
        else sorted(storms_by_id.values(), key=lambda x: (x.start_time, x.gst_id))
    )
    sep_list = (
        None
        if ("SEP" in by_endpoint and sep_raw is None)
        else sorted(seps_by_id.values(), key=lambda x: (x.event_time, x.sep_id))
    )

    return NormalizedDataset(
        cmes=cme_list,
        cme_analyses=analysis_list,
        ips=ips_list,
        flares=flr_list,
        storms=gst_list,
        seps=sep_list,
        fetch_status=status,
    )


def _analysis_key(a: CMEAnalysis) -> tuple[Any, ...]:
    return (
        a.associated_cme_id,
        a.submission_time.isoformat() if a.submission_time else None,
        a.time21_5.isoformat() if a.time21_5 else None,
        a.latitude,
        a.longitude,
        a.half_angle,
        a.speed,
        a.type,
        a.catalog,
    )
