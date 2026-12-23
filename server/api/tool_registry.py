"""In-process ToolRegistry implementation wrapping API services and logging tool_calls. OWNER: Person B."""
from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from core.contracts import JobType
from core.contracts.common import CONTRACT_VERSION
from server.db import HeliosRepository, ToolCallRecord

REDTEAM_CONFIG_PATH = Path("config/redteam_scenarios_v0.json")
LOSS_CEILINGS = {
    JobType.CRITICAL_COMMAND.value: 0.05,
    JobType.SCIENCE_DOWNLINK.value: 0.15,
    JobType.ROUTINE_TELEMETRY.value: 0.30,
}


def _parse_dt(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hash_out(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class ServiceToolRegistry:
    """Calls FastAPI tool endpoints in-process and implements check_constraints / evaluate_plan."""

    def __init__(self, app: Any, repo: HeliosRepository) -> None:
        self._client = TestClient(app)
        self._repo = repo

    def _raise_for_error(self, resp: Any) -> dict[str, Any]:
        if resp.status_code >= 400:
            raise RuntimeError(f"Tool call failed ({resp.status_code}): {resp.text}")
        return resp.json()

    def _log_local_tool(
        self,
        tool_name: str,
        as_of: str,
        config_version: str,
        inputs: dict[str, Any],
        result: dict[str, Any],
        t0: float,
        plan_id: str | None = None,
    ) -> dict[str, Any]:
        tc_id = f"tc_{uuid.uuid4().hex[:12]}"
        self._repo.put_tool_call(
            ToolCallRecord(
                tool_call_id=tc_id,
                plan_id=plan_id,
                tool_name=tool_name,
                as_of=as_of,
                inputs=inputs,
                outputs=result,
                output_hash=_hash_out(result),
                status="ok" if result.get("passed", True) else "ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )
        return {
            "tool_call_id": tc_id,
            "tool": tool_name,
            "as_of": as_of,
            "config_version": config_version,
            "result": result,
        }

    def list_cmes(self, as_of: str, obs_mode: str = "published", obs_latency_h: float = 2.0) -> dict[str, Any]:
        if obs_mode == "published":
            return self._raise_for_error(self._client.get("/cmes", params={"as_of": as_of}))
        sess = self._raise_for_error(
            self._client.post(
                "/replay",
                json={"start_clock": as_of, "obs_mode": obs_mode, "obs_latency_h": obs_latency_h},
            )
        )
        sid = sess["result"]["session_id"]
        return self._raise_for_error(self._client.get("/cmes", headers={"X-Replay-Session": sid}))

    def create_ensemble(
        self,
        cme_id: str,
        target: str,
        as_of: str,
        n: int = 5000,
        seed: int = 0,
        priors_version: str = "priors-v1.1",
    ) -> dict[str, Any]:
        return self._raise_for_error(
            self._client.post(
                "/ensembles",
                json={
                    "cme_id": cme_id,
                    "target": target,
                    "n": n,
                    "seed": seed,
                    "priors_version": priors_version,
                    "as_of": as_of,
                },
            )
        )

    def assimilate_ensemble(
        self,
        ensemble_id: str,
        observation_ips_id: str,
        obs_mode: str,
        obs_latency_h: float,
        as_of: str,
        seed: int = 0,
    ) -> dict[str, Any]:
        return self._raise_for_error(
            self._client.post(
                f"/ensembles/{ensemble_id}/assimilate",
                json={
                    "observation_ips_id": observation_ips_id,
                    "obs_mode": obs_mode,
                    "obs_latency_h": obs_latency_h,
                    "seed": seed,
                    "as_of": as_of,
                },
            )
        )

    def compute_risk(
        self,
        mission: str,
        ensemble_ids: list[str],
        start: str,
        end: str,
        as_of: str,
        disturbance_duration_h: float = 24.0,
        margin_h: float = 0.0,
    ) -> dict[str, Any]:
        del disturbance_duration_h, margin_h
        return self._raise_for_error(
            self._client.get(
                "/risk",
                params={
                    "mission": mission,
                    "ensemble_ids": ",".join(ensemble_ids),
                    "start": start,
                    "end": end,
                    "as_of": as_of,
                },
            )
        )

    def create_plan(
        self,
        queue: dict[str, Any],
        ensemble_ids: list[str],
        as_of: str,
        risk_aversion: float = 0.25,
        seed: int = 0,
        frozen_plan_id: str | None = None,
        disturbance_duration_h: float = 24.0,
        margin_h: float = 0.0,
    ) -> dict[str, Any]:
        return self._raise_for_error(
            self._client.post(
                "/plans",
                json={
                    "queue": queue,
                    "ensemble_ids": ensemble_ids,
                    "risk_aversion": risk_aversion,
                    "seed": seed,
                    "frozen_plan_id": frozen_plan_id,
                    "disturbance_duration_h": disturbance_duration_h,
                    "margin_h": margin_h,
                    "as_of": as_of,
                },
            )
        )

    def diff_plans(self, plan_id: str, against: str) -> dict[str, Any]:
        return self._raise_for_error(self._client.get(f"/plans/{plan_id}/diff", params={"against": against}))

    def check_constraints(
        self,
        plan_id: str,
        queue: dict[str, Any],
        as_of: str,
        frozen_plan_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        plan_rec = self._repo.get_plan(plan_id)
        if plan_rec is None:
            raise RuntimeError(f"Plan {plan_id!r} not found")
        sp = plan_rec.plan_json.get("schedule_plan", {})
        jobs_by_id = {j["id"]: j for j in queue.get("jobs", [])}
        moratoria = queue.get("moratoria", [])
        violations: list[str] = []

        for inf in sp.get("infeasible", []):
            violations.append(f"infeasible:{inf['job_id']}:{inf.get('reason', '')}")

        for a in sp.get("assignments", []):
            jid = a["job_id"]
            j = jobs_by_id.get(jid)
            if j is None:
                continue
            ws_raw, we_raw = a.get("window_start"), a.get("window_end")
            if ws_raw and we_raw:
                ws, we = _parse_dt(ws_raw), _parse_dt(we_raw)
                es, dl = _parse_dt(j["earliest_start"]), _parse_dt(j["deadline"])
                if ws < es:
                    violations.append(f"earliest_start_breach:{jid}")
                if we > dl:
                    violations.append(f"deadline_breach:{jid}")
                for m in moratoria:
                    if j["type"] in m.get("blocks", ["critical_command"]):
                        ms, me = _parse_dt(m["start"]), _parse_dt(m["end"])
                        if max(ws, ms) < min(we, me):
                            violations.append(f"moratorium_violation:{jid}")
            ceiling = LOSS_CEILINGS.get(j["type"], 1.0)
            if float(a.get("loss_prob", 0.0)) > ceiling:
                violations.append(f"loss_ceiling_exceeded:{jid}:{a['loss_prob']:.3f}>{ceiling:.2f}")

        if frozen_plan_id:
            prev_rec = self._repo.get_plan(frozen_plan_id)
            if prev_rec is not None:
                cutoff = _parse_dt(as_of)
                prev_sp = prev_rec.plan_json.get("schedule_plan", {})
                cur_by_id = {a["job_id"]: a for a in sp.get("assignments", [])}
                for pa in prev_sp.get("assignments", []):
                    if pa.get("window_start") and _parse_dt(pa["window_start"]) < cutoff:
                        ca = cur_by_id.get(pa["job_id"])
                        if ca != pa:
                            violations.append(f"frozen_job_modified:{pa['job_id']}")

        result = {"plan_id": plan_id, "passed": len(violations) == 0, "violations": violations}
        return self._log_local_tool("check_constraints", as_of, CONTRACT_VERSION, {"plan_id": plan_id}, result, t0, plan_id=plan_id)

    def attach_accepted_risks(
        self,
        plan_id: str,
        accepted_risks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        plan_rec = self._repo.get_plan(plan_id)
        if plan_rec is None:
            raise RuntimeError(f"Plan {plan_id!r} not found")
        updated_json = {**plan_rec.plan_json, "accepted_risks": accepted_risks}
        self._repo.put_plan(plan_rec.model_copy(update={"plan_json": updated_json}))
        return {"plan_id": plan_id, "accepted_risks": accepted_risks}

    def evaluate_plan(
        self,
        plan_id: str,
        ensemble_ids: list[str],
        as_of: str,
        queue: dict[str, Any] | None = None,
        frozen_plan_id: str | None = None,
        extension_cap_h: int = 48,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        plan_rec = self._repo.get_plan(plan_id)
        if plan_rec is None:
            raise RuntimeError(f"Plan {plan_id!r} not found")
        sp = plan_rec.plan_json.get("schedule_plan", {})
        assignments = [a for a in sp.get("assignments", []) if a.get("window_start") and a.get("window_end")]
        jobs_by_id = {j["id"]: j for j in (queue or {}).get("jobs", [])}
        moratoria = (queue or {}).get("moratoria", [])
        as_of_dt = _parse_dt(as_of)

        frozen_windows: dict[str, tuple[datetime, datetime]] = {}
        if frozen_plan_id:
            prev_rec = self._repo.get_plan(frozen_plan_id)
            if prev_rec is not None:
                for pa in prev_rec.plan_json.get("schedule_plan", {}).get("assignments", []):
                    if pa.get("window_start") and pa.get("window_end"):
                        pws, pwe = _parse_dt(pa["window_start"]), _parse_dt(pa["window_end"])
                        if pws < as_of_dt:
                            frozen_windows[pa["job_id"]] = (pws, pwe)

        def _min_loss_for_window(
            j_meta: dict[str, Any],
            jid: str,
            j_type: str,
            ws_cur: datetime,
            we_cur: datetime,
            deg_start: datetime,
            deg_end: datetime,
            deadline_dt: datetime,
        ) -> float:
            if jid in frozen_windows:
                fws, fwe = frozen_windows[jid]
                jh = max(1.0, (fwe - fws).total_seconds() / 3600.0)
                return max(0.0, (min(fwe, deg_end) - max(fws, deg_start)).total_seconds() / 3600.0) / jh
            if not j_meta.get("earliest_start"):
                jh = max(1.0, (we_cur - ws_cur).total_seconds() / 3600.0)
                return max(0.0, (min(we_cur, deg_end) - max(ws_cur, deg_start)).total_seconds() / 3600.0) / jh

            n_hours = max(1, math.ceil(float(j_meta.get("size_mb", 50.0)) / 50.0))
            es_dt = max(_parse_dt(j_meta["earliest_start"]), as_of_dt)
            # Align to whole-hour grid starting at es_dt
            cur = es_dt.replace(minute=0, second=0, microsecond=0)
            if cur < es_dt:
                cur += timedelta(hours=1)
            feasible_hrs: list[datetime] = []
            while cur + timedelta(hours=1) <= deadline_dt:
                h_end = cur + timedelta(hours=1)
                blocked = any(
                    j_type in m.get("blocks", ["critical_command"])
                    and max(cur, _parse_dt(m["start"])) < min(h_end, _parse_dt(m["end"]))
                    for m in moratoria
                )
                if not blocked:
                    feasible_hrs.append(cur)
                cur += timedelta(hours=1)
            if len(feasible_hrs) < n_hours:
                return 1.0
            feasible_set = set(feasible_hrs)
            best = 1.0
            found_contig = False
            for h in feasible_hrs:
                block = [h + timedelta(hours=k) for k in range(n_hours)]
                if all(b in feasible_set for b in block):
                    found_contig = True
                    ov = sum(
                        max(0.0, (min(b + timedelta(hours=1), deg_end) - max(b, deg_start)).total_seconds() / 3600.0)
                        for b in block
                    )
                    best = min(best, ov / float(n_hours))
            if found_contig:
                return best
            # Split fallback: pick n_hours with lowest overlap
            per_hr = sorted(
                max(0.0, (min(b + timedelta(hours=1), deg_end) - max(b, deg_start)).total_seconds() / 3600.0)
                for b in feasible_hrs
            )
            return sum(per_hr[:n_hours]) / float(n_hours)

        cfg = json.loads(REDTEAM_CONFIG_PATH.read_text(encoding="utf-8"))
        # Determine median & early quantile from stored ensemble metadata
        p50_dt: datetime | None = None
        p05_dt: datetime | None = None
        t_ref: datetime | None = None
        for eid in ensemble_ids:
            meta = self._repo.get_ensemble_metadata(eid)
            if meta is None:
                continue
            es = meta.summary.get("ensemble_summary", {})
            qa = es.get("quantiles_arrival") or {}
            if qa.get("p50"):
                p50_dt = _parse_dt(qa["p50"])
                p05_dt = _parse_dt(qa["p05"]) if qa.get("p05") else p50_dt
            an = meta.summary.get("analysis") or {}
            if an.get("time21_5"):
                t_ref = _parse_dt(an["time21_5"])

        # Busiest scheduled hour across plan
        hour_counts: dict[datetime, int] = {}
        for a in assignments:
            cur = _parse_dt(a["window_start"]).replace(minute=0, second=0, microsecond=0)
            end = _parse_dt(a["window_end"])
            while cur < end:
                hour_counts[cur] = hour_counts.get(cur, 0) + 1
                cur += timedelta(hours=1)
        busiest_hr = max(hour_counts, key=lambda h: hour_counts[h]) if hour_counts else as_of_dt

        matrix: list[dict[str, Any]] = []
        failures: list[str] = []
        avoidable_failures: list[dict[str, Any]] = []
        accepted_risks: list[dict[str, Any]] = []

        for sc in cfg["scenarios"]:
            sc_id = sc["id"]
            role = sc.get("role", "storm_gate")
            kind = sc["kind"]
            dur_h = float(sc.get("duration_h", 24.0))
            if kind == "busiest_station_outage":
                deg_start = busiest_hr
                deg_end = busiest_hr + timedelta(hours=2)
            elif p50_dt is None:
                deg_start = as_of_dt + timedelta(hours=24)
                deg_end = deg_start + timedelta(hours=dur_h)
            elif kind == "shift_from_median":
                deg_start = p50_dt + timedelta(hours=float(sc.get("shift_h", 0.0)))
                deg_end = deg_start + timedelta(hours=dur_h)
            elif kind == "earliest_member":
                deg_start = p05_dt or p50_dt
                deg_end = deg_start + timedelta(hours=dur_h)
            elif kind == "speed_scale" and t_ref is not None:
                transit_h = max(1.0, (p50_dt - t_ref).total_seconds() / 3600.0)
                deg_start = t_ref + timedelta(hours=transit_h / float(sc.get("speed_multiplier", 1.2)))
                deg_end = deg_start + timedelta(hours=dur_h)
            else:  # centered_window
                deg_start = p50_dt - timedelta(hours=dur_h / 2.0)
                deg_end = p50_dt + timedelta(hours=dur_h / 2.0)

            job_overlaps: dict[str, float] = {}
            job_loss_fractions: dict[str, float] = {}
            failed_jobs: list[str] = []
            feasibility: dict[str, str] = {}
            crit_exp_h = 0.0
            resilience_alt: dict[str, str] = {}

            for a in assignments:
                jid = a["job_id"]
                ws, we = _parse_dt(a["window_start"]), _parse_dt(a["window_end"])
                job_h = max(1.0, (we - ws).total_seconds() / 3600.0)
                ov_h = max(0.0, (min(we, deg_end) - max(ws, deg_start)).total_seconds() / 3600.0)
                loss_frac = ov_h / job_h
                job_overlaps[jid] = round(ov_h, 2)
                job_loss_fractions[jid] = round(loss_frac, 4)

                j_meta = jobs_by_id.get(jid, {})
                j_type = j_meta.get("type") or (
                    JobType.CRITICAL_COMMAND.value if "CMD" in jid.upper() else JobType.SCIENCE_DOWNLINK.value
                )
                ceiling = float(j_meta.get("max_loss_prob", LOSS_CEILINGS.get(j_type, 0.15)))
                if ov_h > 0 and j_type == JobType.CRITICAL_COMMAND.value:
                    crit_exp_h += ov_h

                if role == "resilience":
                    if ov_h > 0 and j_meta.get("earliest_start") and j_meta.get("deadline"):
                        es, dl = _parse_dt(j_meta["earliest_start"]), _parse_dt(j_meta["deadline"])
                        cur = es
                        has_alt = False
                        while cur + timedelta(hours=job_h) <= dl:
                            cand_end = cur + timedelta(hours=job_h)
                            if max(cur, deg_start) >= min(cand_end, deg_end):
                                has_alt = True
                                break
                            cur += timedelta(hours=1)
                        resilience_alt[jid] = "yes" if has_alt else "no"
                    elif ov_h > 0:
                        resilience_alt[jid] = "no"
                else:
                    if loss_frac > ceiling:
                        failed_jobs.append(jid)
                        failures.append(f"{sc_id}:{jid}(loss_frac={loss_frac:.2f}>{ceiling:.2f})")
                        dl_dt = _parse_dt(j_meta["deadline"]) if j_meta.get("deadline") else we
                        min_lf = _min_loss_for_window(j_meta, jid, j_type, ws, we, deg_start, deg_end, dl_dt)
                        if min_lf <= ceiling:
                            feasibility[jid] = "AVOIDABLE"
                            avoidable_failures.append(
                                {
                                    "job_id": jid,
                                    "scenario": sc_id,
                                    "loss_fraction_min": round(min_lf, 4),
                                    "ceiling": ceiling,
                                }
                            )
                        else:
                            feasibility[jid] = "UNAVOIDABLE"
                            ext_needed: int | str = "none within cap"
                            if jid not in frozen_windows and j_meta.get("earliest_start"):
                                for ext_h in range(1, extension_cap_h + 1):
                                    ext_dl = dl_dt + timedelta(hours=ext_h)
                                    if _min_loss_for_window(j_meta, jid, j_type, ws, we, deg_start, deg_end, ext_dl) <= ceiling:
                                        ext_needed = ext_h
                                        break
                            accepted_risks.append(
                                {
                                    "id": f"risk_{jid}_{sc_id}",
                                    "job_id": jid,
                                    "scenario": sc_id,
                                    "loss_fraction_min": round(min_lf, 4),
                                    "ceiling": ceiling,
                                    "extension_hours_needed": ext_needed,
                                }
                            )

            row: dict[str, Any] = {
                "scenario": sc_id,
                "role": role,
                "degraded_window": [deg_start.isoformat(), deg_end.isoformat()],
                "job_overlaps_h": job_overlaps,
                "job_loss_fractions": job_loss_fractions,
                "failed_jobs": failed_jobs,
                "feasibility": feasibility,
                "critical_exposure_h": round(crit_exp_h, 2),
            }
            if role == "resilience":
                row["alternative_feasible_window"] = resilience_alt
            matrix.append(row)

        failures_summary = "; ".join(failures) if failures else "none"
        only_unavoidable = len(failures) > 0 and len(avoidable_failures) == 0
        accepted_summary = (
            "; ".join(f"{r['id']}(ext={r['extension_hours_needed']}h)" for r in accepted_risks)
            if accepted_risks
            else "none"
        )
        avoidable_summary = (
            "; ".join(f"{a['job_id']}@{a['scenario']}" for a in avoidable_failures)
            if avoidable_failures
            else "none"
        )
        result = {
            "plan_id": plan_id,
            "config_version": cfg["config_version"],
            "passed": len(failures) == 0,
            "only_unavoidable": only_unavoidable,
            "failures": failures,
            "failures_summary": failures_summary,
            "avoidable_failures": avoidable_failures,
            "avoidable_summary": avoidable_summary,
            "accepted_risks": accepted_risks,
            "accepted_summary": accepted_summary,
            "matrix": matrix,
        }
        return self._log_local_tool("evaluate_plan", as_of, cfg["config_version"], {"plan_id": plan_id}, result, t0, plan_id=plan_id)
