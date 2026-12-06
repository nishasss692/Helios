import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from core.ingestion.normalize import CME, IPS, NormalizedDataset
from core.physics.assimilation import regularize_parameters, reweight_and_resample
from core.physics.dbm import AU_KM, DEFAULT_R0_KM, Priors, arrival_time_s, sample_members
from core.physics.matching import match_cmes_and_shocks


def test_one_to_one_matching_excludes_multi_cme_shocks():
    t0 = datetime(2023, 11, 27, 20, 0, tzinfo=timezone.utc)
    c1 = CME(activity_id="CME-1", start_time=t0, as_of_basis="fallback_lag")
    c2 = CME(activity_id="CME-2", start_time=t0, as_of_basis="fallback_lag")
    s_clean = IPS(
        activity_id="IPS-CLEAN",
        location="Earth",
        event_time=t0,
        as_of_basis="fallback_lag",
        linked_events=["CME-1"],
    )
    s_ambig = IPS(
        activity_id="IPS-AMBIG",
        location="Earth",
        event_time=t0,
        as_of_basis="fallback_lag",
        linked_events=["CME-1", "CME-2"],
    )
    s_orphan = IPS(
        activity_id="IPS-ORPHAN",
        location="Earth",
        event_time=t0,
        as_of_basis="fallback_lag",
        linked_events=[],
    )

    rep = match_cmes_and_shocks([c1, c2], [s_clean, s_ambig, s_orphan])
    assert [m.ips_id for m in rep.matches] == ["IPS-CLEAN"]
    assert [a.ips_id for a in rep.ambiguous_shocks] == ["IPS-AMBIG"]
    assert rep.ambiguous_shocks[0].reason == "multi_cme_link"
    assert [u.activity_id for u in rep.unmatched_shocks] == ["IPS-ORPHAN"]


def test_matching_on_nov2023_snapshot_if_present():
    snap = Path("data/snapshots/donki_snapshot.json")
    if not snap.exists():
        return
    ds = NormalizedDataset.model_validate_json(snap.read_text(encoding="utf-8"))
    rep = match_cmes_and_shocks(ds.cmes or [], ds.ips or [])
    ambig_ids = {a.ips_id for a in rep.ambiguous_shocks}
    assert "2023-11-30T23:29:00-IPS-001" in ambig_ids
    assert all(m.ips_id not in ambig_ids for m in rep.matches)


def test_synthetic_truth_coverage_200_events():
    t0 = time.perf_counter()
    rng = np.random.default_rng(12345)
    priors = Priors()
    n_events = 200
    n_members = 500
    obs_sigma_h = 3.0
    d_earth = AU_KM
    d_sta = 0.96 * AU_KM

    prior_cov_50 = 0
    prior_cov_90 = 0
    post_cov_50 = 0
    post_cov_90 = 0
    prior_widths: list[float] = []
    post_widths: list[float] = []
    collapsed_count = 0

    for i in range(n_events):
        v0_nom = float(rng.uniform(400.0, 1400.0))
        v_true, w_true, g_true = sample_members(v0_nom, n=1, seed=10_000 + i, priors=priors)
        t_earth_true_h = float(arrival_time_s(v_true[0], w_true[0], g_true[0], d_earth, DEFAULT_R0_KM)) / 3600.0
        t_sta_true_h = float(arrival_time_s(v_true[0], w_true[0], g_true[0], d_sta, DEFAULT_R0_KM)) / 3600.0
        t_sta_obs_h = t_sta_true_h + float(rng.normal(0.0, obs_sigma_h))

        v0, w, g = sample_members(v0_nom, n=n_members, seed=20_000 + i, priors=priors)
        t_earth_prior_h = arrival_time_s(v0, w, g, d_earth, DEFAULT_R0_KM) / 3600.0
        t_sta_pred_h = arrival_time_s(v0, w, g, d_sta, DEFAULT_R0_KM) / 3600.0

        pq = np.quantile(t_earth_prior_h, [0.05, 0.25, 0.75, 0.95])
        prior_widths.append(float(pq[3] - pq[0]))
        if pq[1] <= t_earth_true_h <= pq[2]:
            prior_cov_50 += 1
        if pq[0] <= t_earth_true_h <= pq[3]:
            prior_cov_90 += 1

        outcome = reweight_and_resample(
            t_sta_pred_h, t_sta_obs_h, sigma_h=obs_sigma_h, seed=30_000 + i, min_ess=25.0
        )
        if outcome.ess_collapsed:
            collapsed_count += 1
        if outcome.resampled_indices is not None:
            idx = outcome.resampled_indices
            v0_p, w_p, g_p = regularize_parameters(
                v0[idx], w[idx], g[idx], seed=40_000 + i, jitter_frac=0.05
            )
        else:
            v0_p, w_p, g_p = v0, w, g

        t_earth_post_h = arrival_time_s(v0_p, w_p, g_p, d_earth, DEFAULT_R0_KM) / 3600.0
        qq = np.quantile(t_earth_post_h, [0.05, 0.25, 0.75, 0.95])
        post_widths.append(float(qq[3] - qq[0]))
        if qq[1] <= t_earth_true_h <= qq[2]:
            post_cov_50 += 1
        if qq[0] <= t_earth_true_h <= qq[3]:
            post_cov_90 += 1

    elapsed = time.perf_counter() - t0
    assert elapsed < 60.0, f"Synthetic coverage test took {elapsed:.2f}s (limit 60s)"
    assert float(np.mean(post_widths)) < float(np.mean(prior_widths))
    assert prior_cov_90 / n_events > 0.80
    assert post_cov_90 / n_events > 0.70
