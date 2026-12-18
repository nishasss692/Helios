"""Compute 2022 TRAIN frontier (critical exposure vs on_time_utility) and save table + plot. OWNER: Person A."""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from core.benchmarks.calibration import load_priors_config
from core.benchmarks.run_benchmark import (
    compute_frontier,
    load_year_events_with_audit,
    print_label_audit,
)

MARGIN_GRID = (0.0, 3.0, 6.0, 12.0, 24.0)
RISK_AVERSION_GRID = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0)
LATENESS_WEIGHT = 0.05


def main() -> int:
    snap_dir = Path("data/snapshots/full")
    out_dir = Path("docs/figures")
    out_dir.mkdir(parents=True, exist_ok=True)

    v11_cfg, _ = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    _, _, audit, _ = load_year_events_with_audit(2022, snap_dir, v11_cfg, final=False)
    print_label_audit(audit)

    rows = compute_frontier(
        year=2022,
        snapshot_dir=snap_dir,
        final=False,
        include_false_alarms=True,
        margin_grid=MARGIN_GRID,
        risk_aversion_grid=RISK_AVERSION_GRID,
        seed=0,
        n_members=1000,
        lateness_weight=LATENESS_WEIGHT,
    )

    csv_path = out_dir / "frontier_2022.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "planner",
                "param_name",
                "param_value",
                "on_time_utility_mean",
                "on_time_utility_ci_lo",
                "on_time_utility_ci_hi",
                "crit_exposed_h_mean",
                "crit_exposed_h_ci_lo",
                "crit_exposed_h_ci_hi",
                "delivered_value_mean",
                "late_delivery_mean",
                "jobs_missed_deadline_mean",
            ]
        )
        print("\n=== 2022 TRAIN FRONTIER (hits + clean false alarms, per-event means) ===")
        for pt in rows:
            ut = pt.metrics["on_time_utility"]
            ce = pt.metrics["critical_commands_exposed_h"]
            dv = pt.metrics["delivered_value"]
            ld = pt.metrics["late_delivery"]
            md = pt.metrics["jobs_missed_deadline"]
            writer.writerow(
                [
                    pt.planner,
                    pt.param_name,
                    pt.param_value,
                    round(ut[0], 4),
                    round(ut[1], 4),
                    round(ut[2], 4),
                    round(ce[0], 4),
                    round(ce[1], 4),
                    round(ce[2], 4),
                    round(dv[0], 4),
                    round(ld[0], 4),
                    round(md[0], 4),
                ]
            )
            print(
                f"{pt.planner:12s} | {pt.param_name:14s}={pt.param_value:5.2f} | "
                f"on_time={ut[0]:6.2f} [{ut[1]:.2f},{ut[2]:.2f}] | "
                f"crit_exp={ce[0]:.2f}h [{ce[1]:.2f},{ce[2]:.2f}] | missed={md[0]:.2f}"
            )

    fig, ax = plt.subplots(figsize=(7.5, 5.0), dpi=150)
    for planner, label, marker, color in [
        ("oracle", "Oracle (truth mask)", "*", "#2ca02c"),
        ("naive", "Naive (geometry only)", "X", "#7f7f7f"),
    ]:
        pts = [r for r in rows if r.planner == planner]
        ax.scatter(
            [r.metrics["critical_commands_exposed_h"][0] for r in pts],
            [r.metrics["on_time_utility"][0] for r in pts],
            label=label,
            marker=marker,
            s=110,
            color=color,
            zorder=5,
        )

    rule_pts = [r for r in rows if r.planner == "rule_based"]
    ax.plot(
        [r.metrics["critical_commands_exposed_h"][0] for r in rule_pts],
        [r.metrics["on_time_utility"][0] for r in rule_pts],
        marker="s",
        label="Rule-based (margin_h grid)",
        color="#ff7f0e",
    )
    for r in rule_pts:
        ax.annotate(
            f"m={r.param_value:g}h",
            (r.metrics["critical_commands_exposed_h"][0], r.metrics["on_time_utility"][0]),
            textcoords="offset points",
            xytext=(5, 4),
            fontsize=8,
        )

    hel_pts = [r for r in rows if r.planner == "helios"]
    ax.plot(
        [r.metrics["critical_commands_exposed_h"][0] for r in hel_pts],
        [r.metrics["on_time_utility"][0] for r in hel_pts],
        marker="o",
        label="HELIOS (risk_aversion grid)",
        color="#1f77b4",
    )
    for r in hel_pts:
        ax.annotate(
            f"ra={r.param_value:g}",
            (r.metrics["critical_commands_exposed_h"][0], r.metrics["on_time_utility"][0]),
            textcoords="offset points",
            xytext=(5, -10),
            fontsize=8,
        )

    ax.set_xlabel("Critical commands exposed (hours / event, lower is better)")
    ax.set_ylabel("On-time utility (value / event, higher is better)")
    ax.set_title("2022 TRAIN Frontier: Critical Exposure vs On-Time Utility")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=8)
    fig.tight_layout()
    png_path = out_dir / "frontier_2022.png"
    fig.savefig(png_path)
    plt.close(fig)
    print(f"\nSaved {csv_path} and {png_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
