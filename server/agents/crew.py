"""Deterministic agent state machine (no physics, scheduling, or approval tools). OWNER: Person B."""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from server.agents.llm import (
    QUOTED_DATA_SYSTEM_RULE,
    BriefDraft,
    ForecastChoice,
    LLMClient,
    RevisionChoice,
    TriggerSelection,
    quote_external_data,
)
from server.agents.provenance import check_provenance, render_brief
from server.agents.tools import ToolRegistry
from server.db import HeliosRepository, RunEventRecord, utc_now_iso

MAX_PLAN_LOOPS = 3
PROMPT_VERSION = "crew-v0"


def _hash_dict(d: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def run_agent_crew(
    run_id: str,
    mission_id: str,
    as_of: str,
    trigger: str,
    job_queue: dict[str, Any],
    registry: ToolRegistry,
    llm: LLMClient,
    repo: HeliosRepository,
    obs_mode: str = "published",
    obs_latency_h: float = 2.0,
    frozen_plan_id: str | None = None,
) -> dict[str, Any]:
    """Execute Trigger -> Watcher -> Forecaster -> Planner -> RedTeam -> Verifier -> Briefer -> AwaitApproval."""
    seq = 0
    tool_outputs: dict[str, Any] = {}

    def _emit(agent: str, state: str, inp: dict[str, Any], out: dict[str, Any], tc_ids: list[str], t0: float) -> None:
        nonlocal seq
        seq += 1
        repo.put_run_event(
            RunEventRecord(
                run_id=run_id,
                seq=seq,
                agent=agent,
                state=state,
                input_hash=_hash_dict(inp),
                output=out,
                tool_call_ids=tc_ids,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

    def _record_env(env: dict[str, Any]) -> str:
        tc_id = env["tool_call_id"]
        tool_outputs[tc_id] = env
        return tc_id

    repo.update_run(run_id, status="running", progress=0.1, updated_at=utc_now_iso())

    # 1. Trigger & Watcher
    t0 = time.perf_counter()
    _emit("Trigger", "triggered", {"trigger": trigger, "as_of": as_of}, {"trigger": trigger}, [], t0)

    t0 = time.perf_counter()
    cmes_env = registry.list_cmes(as_of=as_of, obs_mode=obs_mode, obs_latency_h=obs_latency_h)
    cmes_tc = _record_env(cmes_env)
    cmes = cmes_env["result"]["cmes"]
    if not cmes:
        _emit("Watcher", "no_cmes", {"as_of": as_of}, {"error": "No visible CMEs"}, [cmes_tc], t0)
        res = {"status": "failed", "error": "No visible CMEs at as_of"}
        repo.update_run(run_id, status="failed", progress=1.0, updated_at=utc_now_iso(), error=res["error"])
        return res

    candidate_ids = [c["activity_id"] for c in cmes]
    preferred = trigger if trigger != "auto" and trigger in candidate_ids else candidate_ids[-1]
    notes_blocks = [
        quote_external_data(
            c["activity_id"],
            (c.get("latest_analysis") or {}).get("note") or "",
        )
        for c in cmes
    ]
    watcher_prompt = json.dumps(
        {
            "as_of": as_of,
            "candidate_cme_ids": candidate_ids,
            "preferred_cme_id": preferred,
            "quoted_notes": notes_blocks,
        }
    )
    trig_sel = llm.complete_json(TriggerSelection, QUOTED_DATA_SYSTEM_RULE, watcher_prompt, PROMPT_VERSION)
    chosen_cme_id = trig_sel.cme_id if trig_sel.cme_id in candidate_ids else preferred
    chosen_cme = next(c for c in cmes if c["activity_id"] == chosen_cme_id)
    _emit(
        "Watcher",
        "selected_cme",
        {"trigger": trigger, "as_of": as_of},
        {"cme_id": chosen_cme_id, "priority": trig_sel.priority, "rationale_code": trig_sel.rationale_code},
        [cmes_tc],
        t0,
    )

    # 2. Forecaster: find usable upstream observations (other than target itself) and assimilate
    repo.update_run(run_id, status="running", progress=0.3, updated_at=utc_now_iso())
    t0 = time.perf_counter()
    target_default = "earth" if "earth" in mission_id.lower() else ("mars" if "mars" in mission_id.lower() else "moon")
    shocks = chosen_cme.get("linked_shocks") or []
    allowed_locs = {"stereo a", "earth", "mars"} - {target_default}
    upstream_shocks = [
        s for s in shocks if (s.get("location") or "").strip().lower() in allowed_locs
    ]
    fc_prompt = json.dumps(
        {
            "cme_id": chosen_cme_id,
            "target": target_default,
            "session_obs_mode": obs_mode,
            "has_usable_observation": len(upstream_shocks) > 0,
        }
    )
    fc_choice = llm.complete_json(ForecastChoice, QUOTED_DATA_SYSTEM_RULE, fc_prompt, PROMPT_VERSION)
    fc_tcs: list[str] = []

    ens_env = registry.create_ensemble(cme_id=chosen_cme_id, target=fc_choice.target, as_of=as_of)
    ens_tc = _record_env(ens_env)
    fc_tcs.append(ens_tc)
    active_ens_id = ens_env["result"]["ensemble"]["ensemble_id"]
    active_ens_tc = ens_tc
    assim_tc: str | None = None
    assimilated_obs_ids: list[str] = []

    for obs in upstream_shocks:
        if not fc_choice.use_observation:
            continue
        try:
            assim_env = registry.assimilate_ensemble(
                ensemble_id=active_ens_id,
                observation_ips_id=obs["activity_id"],
                obs_mode=fc_choice.obs_mode,
                obs_latency_h=obs_latency_h,
                as_of=as_of,
            )
            assim_tc = _record_env(assim_env)
            fc_tcs.append(assim_tc)
            active_ens_id = assim_env["result"]["ensemble"]["ensemble_id"]
            active_ens_tc = assim_tc
            assimilated_obs_ids.append(obs["activity_id"])
        except Exception:
            pass

    fc_out: dict[str, Any] = {
        "ensemble_tc_id": active_ens_tc,
        "prior_tc_id": ens_tc,
        "posterior_ensemble_id": active_ens_id if assimilated_obs_ids else None,
        "assimilated": len(assimilated_obs_ids) > 0,
        "assimilated_obs_ids": assimilated_obs_ids,
        "obs_mode": fc_choice.obs_mode,
    }
    if not assimilated_obs_ids:
        fc_out["no_usable_observation"] = True
        fc_out["message"] = f"No usable upstream observation at {as_of} under obs_mode={fc_choice.obs_mode}."

    _emit(
        "Forecaster",
        "forecast_ready",
        {"cme_id": chosen_cme_id, "obs_mode": fc_choice.obs_mode},
        fc_out,
        fc_tcs,
        t0,
    )

    # 3. Planner <-> RedTeam / Verifier loop (max 3 iterations)
    repo.update_run(run_id, status="running", progress=0.5, updated_at=utc_now_iso())
    disturbance_duration_h = 24.0
    margin_h = 0.0
    tried_revisions: list[str] = []
    plan_id = ""
    plan_tc = ""
    rt_tc = ""
    ver_tc = ""
    rt_result: dict[str, Any] = {}
    ver_result: dict[str, Any] = {}
    failure_reasons: list[str] = []
    passed = False

    for loop_idx in range(MAX_PLAN_LOOPS):
        t0 = time.perf_counter()
        plan_env = registry.create_plan(
            queue=job_queue,
            ensemble_ids=[active_ens_id],
            as_of=as_of,
            risk_aversion=0.25,
            seed=0,
            frozen_plan_id=frozen_plan_id,
            disturbance_duration_h=disturbance_duration_h,
            margin_h=margin_h,
        )
        plan_tc = _record_env(plan_env)
        plan_id = plan_env["result"]["plan"]["plan_id"]
        _emit(
            "Planner",
            f"proposed_loop_{loop_idx + 1}",
            {"disturbance_duration_h": disturbance_duration_h, "margin_h": margin_h, "ensemble_id": active_ens_id},
            {"plan_id": plan_id, "high_risk_fallback_jobs": plan_env["result"].get("high_risk_fallback_jobs", [])},
            [plan_tc],
            t0,
        )

        # RedTeam
        t0 = time.perf_counter()
        rt_env = registry.evaluate_plan(
            plan_id=plan_id,
            ensemble_ids=[active_ens_id],
            as_of=as_of,
            queue=job_queue,
            frozen_plan_id=frozen_plan_id,
        )
        rt_tc = _record_env(rt_env)
        rt_result = rt_env["result"]
        _emit("RedTeam", "evaluated", {"plan_id": plan_id}, rt_result, [rt_tc], t0)

        # Verifier (pure code)
        t0 = time.perf_counter()
        ver_env = registry.check_constraints(
            plan_id=plan_id, queue=job_queue, as_of=as_of, frozen_plan_id=frozen_plan_id
        )
        ver_tc = _record_env(ver_env)
        ver_result = ver_env["result"]
        _emit("Verifier", "checked", {"plan_id": plan_id}, ver_result, [ver_tc], t0)

        failure_reasons = []
        if not ver_result.get("passed", False):
            failure_reasons.extend(ver_result.get("violations", ["verifier_failed"]))
        if not rt_result.get("passed", False):
            failure_reasons.extend(rt_result.get("failures", ["redteam_failed"]))

        if not failure_reasons:
            passed = True
            break

        if loop_idx < MAX_PLAN_LOOPS - 1:
            t0 = time.perf_counter()
            rev_prompt = json.dumps(
                {
                    "loop": loop_idx + 1,
                    "failure_reasons": failure_reasons,
                    "tried_revisions": tried_revisions,
                    "has_usable_observation": len(upstream_shocks) > 0,
                }
            )
            rev = llm.complete_json(RevisionChoice, QUOTED_DATA_SYSTEM_RULE, rev_prompt, PROMPT_VERSION)
            tried_revisions.append(rev.revision)
            if rev.revision == "increase_duration_36h":
                disturbance_duration_h = 36.0
            elif rev.revision == "add_early_margin_6h":
                margin_h = 6.0
            elif rev.revision in ("use_latency_assimilation", "use_idealized_assimilation") and upstream_shocks:
                mode_try = "latency" if rev.revision == "use_latency_assimilation" else "idealized"
                try:
                    a_env = registry.assimilate_ensemble(
                        ensemble_id=ens_env["result"]["ensemble"]["ensemble_id"],
                        observation_ips_id=upstream_shocks[0]["activity_id"],
                        obs_mode=mode_try,
                        obs_latency_h=obs_latency_h,
                        as_of=as_of,
                    )
                    a_tc = _record_env(a_env)
                    assim_tc = a_tc
                    active_ens_id = a_env["result"]["ensemble"]["ensemble_id"]
                    active_ens_tc = a_tc
                except Exception:
                    disturbance_duration_h = 36.0
            _emit("Planner", "revision_selected", {"failures": failure_reasons}, {"revision": rev.revision}, [], t0)

    accepted_risks: list[dict[str, Any]] = []
    why_no_revision_helped = ""
    if passed:
        final_status = "awaiting_approval"
    elif ver_result.get("passed", False) and rt_result.get("only_unavoidable", False):
        accepted_risks = list(rt_result.get("accepted_risks", []))
        registry.attach_accepted_risks(plan_id=plan_id, accepted_risks=accepted_risks)
        final_status = "awaiting_approval"
    else:
        final_status = "needs_human"
        why_no_revision_helped = (
            f"Exhausted {MAX_PLAN_LOOPS} loops ({tried_revisions}); remaining failures: {failure_reasons}"
        )

    # 4. Briefer (always run, including on needs_human; binding tokens only; retry up to 3x if unbound numbers)
    repo.update_run(run_id, status="running", progress=0.85, updated_at=utc_now_iso())
    t0 = time.perf_counter()
    n_jobs = len(plan_env["result"]["schedule_plan"].get("assignments", []))
    plan_revised = len(tried_revisions) > 0
    brief_prompt = json.dumps(
        {
            "ensemble_tc_id": active_ens_tc,
            "plan_tc_id": plan_tc,
            "redteam_tc_id": rt_tc,
            "verifier_tc_id": ver_tc,
            "cmes_tc_id": cmes_tc,
            "assim_tc_id": assim_tc,
            "n_jobs": n_jobs,
            "plan_revised": plan_revised,
            "final_status": final_status,
            "instruction": "Write an operator brief using ONLY {{tc_id.result.path}} tokens and zero raw numbers.",
        }
    )
    rendered_brief = ""
    raw_brief = ""
    for _ in range(3):
        draft = llm.complete_json(BriefDraft, QUOTED_DATA_SYSTEM_RULE, brief_prompt, PROMPT_VERSION)
        if not check_provenance(draft.brief):
            try:
                rendered_brief = render_brief(draft.brief, tool_outputs)
                raw_brief = draft.brief
                break
            except (KeyError, ValueError):
                pass
    if not rendered_brief:
        revised_word = "yes" if plan_revised else "no"
        assim_word = "yes" if assim_tc else "no"
        ess_token = f"{{{{{assim_tc}.result.ess_before}}}}" if assim_tc else "none"
        job_lines = [
            f"- Job {{{{{plan_tc}.result.schedule_plan.assignments.{i}.job_id}}}}: "
            f"action={{{{{plan_tc}.result.schedule_plan.assignments.{i}.action}}}}, "
            f"window={{{{{plan_tc}.result.schedule_plan.assignments.{i}.window_start}}}}.."
            f"{{{{{plan_tc}.result.schedule_plan.assignments.{i}.window_end}}}}, "
            f"loss={{{{{plan_tc}.result.schedule_plan.assignments.{i}.loss_prob}}}}"
            for i in range(n_jobs)
        ]
        if final_status == "needs_human":
            risk_section = (
                f"Avoidable failures: {{{{{rt_tc}.result.avoidable_summary}}}}; "
                "revisions exhausted without resolving avoidable failures or verifier violations.\n"
            )
        else:
            risk_section = f"Accepted risks: {{{{{rt_tc}.result.accepted_summary}}}}.\n"
        raw_brief = (
            f"Decision summary: status={final_status}, "
            f"plan={{{{{plan_tc}.result.plan.plan_id}}}} "
            f"(plan_status={{{{{plan_tc}.result.plan.status}}}}, ensemble={{{{{active_ens_tc}.result.ensemble.ensemble_id}}}}, "
            f"hit_prob={{{{{active_ens_tc}.result.ensemble.hit_prob}}}}).\n"
            "Jobs:\n"
            + ("\n".join(job_lines) if job_lines else "- none")
            + f"\nRed Team: passed={{{{{rt_tc}.result.passed}}}}, "
            f"failures={{{{{rt_tc}.result.failures_summary}}}}, revised={revised_word}.\n"
            + risk_section
            + f"Verifier: passed={{{{{ver_tc}.result.passed}}}}, violations={{{{{ver_tc}.result.violations}}}}.\n"
            f"Observation: obs_mode={{{{{cmes_tc}.result.obs_mode}}}}, assimilated={assim_word}, "
            f"ess_before={ess_token}.\n"
            "What would change this plan: a usable upstream shock observation under the active obs_mode, "
            "a later as_of, or updated job queue deadlines."
        )
        rendered_brief = render_brief(raw_brief, tool_outputs)

    _emit(
        "Briefer",
        "brief_rendered",
        {"plan_id": plan_id},
        {"raw_brief": raw_brief, "rendered_brief": rendered_brief},
        [active_ens_tc, plan_tc, rt_tc, ver_tc],
        t0,
    )

    if final_status == "needs_human":
        final_res = {
            "status": "needs_human",
            "plan_id": plan_id,
            "reasons": failure_reasons,
            "tried_revisions": tried_revisions,
            "why_no_revision_helped": why_no_revision_helped,
            "rendered_brief": rendered_brief,
            "raw_brief": raw_brief,
            "redteam": rt_result,
            "verifier": ver_result,
        }
        repo.update_run(
            run_id,
            status="needs_human",
            progress=1.0,
            updated_at=utc_now_iso(),
            result=final_res,
        )
        _emit("Escalation", "needs_human", {"loops": MAX_PLAN_LOOPS}, final_res, [plan_tc, rt_tc, ver_tc], time.perf_counter())
        return final_res

    final_res = {
        "status": "awaiting_approval",
        "plan_id": plan_id,
        "accepted_risks": accepted_risks,
        "rendered_brief": rendered_brief,
        "raw_brief": raw_brief,
        "redteam": rt_result,
        "verifier": ver_result,
    }
    repo.update_run(
        run_id,
        status="awaiting_approval",
        progress=1.0,
        updated_at=utc_now_iso(),
        result=final_res,
    )
    _emit(
        "AwaitApproval",
        "awaiting_approval",
        {"plan_id": plan_id},
        {"plan_id": plan_id, "accepted_risks": accepted_risks},
        [plan_tc],
        time.perf_counter(),
    )
    return final_res
