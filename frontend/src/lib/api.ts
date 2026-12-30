import type {
  ClockBundle,
  DemoManifest,
  GeometrySeries,
  PlanDiffResult,
  ResultsPayload,
  RunEvent,
  RunPayload,
  ToolCallRecord,
} from "../types";

export function isDemoMode(): boolean {
  return import.meta.env.VITE_DEMO_MODE === "1";
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body?.detail) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export interface DemoDataSet {
  manifest: DemoManifest;
  clock1: ClockBundle;
  clock2: ClockBundle;
  geometryEarth: GeometrySeries;
  geometryMars: GeometrySeries;
  geometryOrbits?: { earth: GeometrySeries; mars: GeometrySeries };
  results: ResultsPayload;
  toolCalls: Record<string, ToolCallRecord>;
}

export async function loadDemoDataSet(): Promise<DemoDataSet> {
  const [manifest, clock1, clock2, geomEarthWrap, geomMarsWrap, geomOrbits, results, toolCalls] = await Promise.all([
    fetchJson<DemoManifest>("/demo-data/manifest.json"),
    fetchJson<ClockBundle>("/demo-data/clock_1.json"),
    fetchJson<ClockBundle>("/demo-data/clock_2.json"),
    fetchJson<{ geometry: GeometrySeries }>("/demo-data/geometry_earth.json"),
    fetchJson<{ geometry: GeometrySeries }>("/demo-data/geometry_mars.json"),
    fetchJson<{ earth: GeometrySeries; mars: GeometrySeries }>("/demo-data/geometry_orbits.json").catch(() => undefined),
    fetchJson<ResultsPayload>("/demo-data/results.json"),
    fetchJson<Record<string, ToolCallRecord>>("/demo-data/tool_calls.json"),
  ]);

  if (!isDemoMode()) {
    try {
      const liveReplay = await fetchJson<{ result: { session_id: string } }>("/api/replay", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cme_id: manifest.cme_id,
          start_clock: manifest.clocks[0]?.clock ?? clock1.clock,
          obs_mode: manifest.obs_mode,
          obs_latency_h: manifest.obs_latency_h,
        }),
      });
      if (liveReplay?.result?.session_id) {
        manifest.session_id = liveReplay.result.session_id;
      }
      const liveResults = await fetchJson<ResultsPayload>("/api/results");
      return {
        manifest,
        clock1,
        clock2,
        geometryEarth: geomEarthWrap.geometry,
        geometryMars: geomMarsWrap.geometry,
        geometryOrbits: geomOrbits,
        results: liveResults,
        toolCalls,
      };
    } catch {
      // Backend offline in static/dev preview; continue with demo bundle
    }
  }

  return {
    manifest,
    clock1,
    clock2,
    geometryEarth: geomEarthWrap.geometry,
    geometryMars: geomMarsWrap.geometry,
    geometryOrbits: geomOrbits,
    results,
    toolCalls,
  };
}

export async function seekReplayClock(
  sessionId: string,
  clockIso: string,
  demoModeOverride = false,
): Promise<string> {
  if (isDemoMode() || demoModeOverride) {
    if (clockIso.startsWith("2024")) {
      throw new Error("2024 test/holdout split is forbidden in replay mode.");
    }
    return clockIso;
  }
  const env = await fetchJson<{ result: { as_of: string } }>(`/api/replay/${sessionId}/seek`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ clock: clockIso }),
  });
  return env.result.as_of;
}

export async function startAgentRun(
  sessionId: string,
  missionId: string,
  cmeId: string,
  asOf: string,
  frozenPlanId?: string,
): Promise<{ run_id: string }> {
  const env = await fetchJson<{ result: { run_id: string } }>("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mission_id: missionId,
      trigger: cmeId,
      replay_session: sessionId,
      as_of: asOf,
      frozen_plan_id: frozenPlanId ?? null,
    }),
  });
  return env.result;
}

export async function pollRunEvents(runId: string, afterSeq: number): Promise<RunEvent[]> {
  const res = await fetchJson<{ events: RunEvent[] }>(`/api/runs/${runId}/events?after_seq=${afterSeq}`);
  return res.events;
}

export async function fetchRunStatus(runId: string): Promise<RunPayload> {
  return fetchJson<RunPayload>(`/api/runs/${runId}`);
}

export async function fetchToolCall(
  toolCallId: string,
  demoToolCalls?: Record<string, ToolCallRecord>,
): Promise<ToolCallRecord> {
  if (demoToolCalls && (isDemoMode() || toolCallId in demoToolCalls)) {
    const found = demoToolCalls[toolCallId];
    if (!found) throw new Error(`Tool call ${toolCallId} not found in demo bundle.`);
    return found;
  }
  return fetchJson<ToolCallRecord>(`/api/tool_calls/${toolCallId}`);
}

export async function decidePlan(
  planId: string,
  decision: "approve" | "reject",
  approver: string,
  comment: string,
  token: string,
  acknowledgedRiskIds: string[],
): Promise<{ status: string; acknowledged_risk_ids: string[] }> {
  if (!token.trim()) {
    throw new Error("Approver token is required (kept in memory only).");
  }
  if (isDemoMode()) {
    return {
      status: decision === "approve" ? "approved" : "rejected",
      acknowledged_risk_ids: decision === "approve" ? acknowledgedRiskIds : [],
    };
  }
  const env = await fetchJson<{ result: { status: string; acknowledged_risk_ids: string[] } }>(
    `/api/plans/${planId}/${decision}`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        approver,
        comment,
        acknowledged_risk_ids: acknowledgedRiskIds,
      }),
    },
  );
  return env.result;
}

export async function fetchPlanDiff(planId: string, againstPlanId: string): Promise<PlanDiffResult> {
  return fetchJson<PlanDiffResult>(`/api/plans/${planId}/diff?against=${encodeURIComponent(againstPlanId)}`);
}
