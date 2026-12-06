from datetime import datetime, timezone

from core.ingestion.normalize import CME, IPS, CMEAnalysis, EnlilSimulation, NormalizedDataset
from scripts.day1_candidates import find_day1_candidates, format_markdown_report


def test_find_day1_candidates_linking_and_counts():
    t0 = datetime(2023, 11, 9, 12, 0, tzinfo=timezone.utc)
    t_sub = datetime(2023, 11, 9, 14, 0, tzinfo=timezone.utc)
    t_est = datetime(2023, 11, 12, 6, 0, tzinfo=timezone.utc)
    t_mod = datetime(2023, 11, 9, 15, 0, tzinfo=timezone.utc)
    t_obs = datetime(2023, 11, 12, 8, 30, tzinfo=timezone.utc)

    ds = NormalizedDataset(
        cmes=[
            CME(activity_id="CME-1", start_time=t0, as_of_basis="fallback_lag"),
            CME(activity_id="CME-2", start_time=t0, as_of_basis="fallback_lag"),
        ],
        cme_analyses=[
            CMEAnalysis(
                associated_cme_id="CME-1",
                submission_time=t_sub,
                as_of_basis="submission_time",
                speed=700.0,
                half_angle=35.0,
                longitude=10.0,
                latitude=-5.0,
                enlil_list=[
                    EnlilSimulation(
                        model_completion_time=t_mod,
                        estimated_shock_arrival_time=t_est,
                        is_earth_associated=True,
                    )
                ],
            ),
            CMEAnalysis(
                associated_cme_id="CME-2",
                submission_time=t_sub,
                as_of_basis="submission_time",
                speed=500.0,
                enlil_list=[EnlilSimulation(model_completion_time=t_mod)],
            ),
        ],
        ips=[
            IPS(
                activity_id="IPS-1",
                event_time=t_obs,
                location="Earth",
                as_of_basis="fallback_lag",
                linked_events=["CME-1"],
            ),
            IPS(
                activity_id="IPS-ORPHAN",
                event_time=t_obs,
                location="STEREO A",
                as_of_basis="fallback_lag",
                linked_events=[],
            ),
        ],
    )

    report = find_day1_candidates(ds)
    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.cme_id == "CME-1"
    assert row.arrival_error_hours == "+2.50"
    assert row.is_earth_associated == "true"
    assert report.cmes_with_enlil_no_shock == 1
    assert report.shocks_with_no_cme == 1
    assert report.ips_earth_count == 1
    md = format_markdown_report(report)
    assert "CME-1" in md
    assert "+2.50" in md
