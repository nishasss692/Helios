"""Run TRAIN-only (2022 fit -> 2023 validate) DBM prior calibration. OWNER: Person A."""
from __future__ import annotations

import argparse
from pathlib import Path

from core.benchmarks.calibration import (
    EvalMetrics,
    evaluate_enlil_baseline,
    evaluate_ensemble,
    fit_priors_nelder_mead,
    load_train_calibration_events,
    save_priors_config,
)
from core.physics.ensemble import EnsembleConfig


def _fmt_ci(triple: tuple[float, float, float], suffix: str = "") -> str:
    est, lo, hi = triple
    return f"{est:.2f}{suffix} [{lo:.2f}, {hi:.2f}]"


def _print_eval(label: str, m: EvalMetrics) -> None:
    print(f"\n--- {label} (n={m.n_events}, hit_forecasts={m.n_hit_forecasts}) ---")
    print(f"  MAE (h)        : {_fmt_ci(m.mae_h)}")
    print(f"  Median AE (h)  : {_fmt_ci(m.median_ae_h)}")
    print(f"  CRPS (h)       : {_fmt_ci(m.crps_h)}")
    print(f"  Cov 50%        : {_fmt_ci(m.cov_50)}")
    print(f"  Cov 90%        : {_fmt_ci(m.cov_90)}")
    print(f"  Mean width (h) : {_fmt_ci(m.mean_width_h)}")
    print(f"  PIT (10 bins)  : {m.pit_counts}")
    if m.brier_score is not None:
        print(f"  Brier (hit)    : {_fmt_ci(m.brier_score)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate DBM priors on 2022-2023 TRAIN split only.")
    parser.add_argument("--snapshot-dir", default="data/snapshots/full")
    parser.add_argument("--out-config", default="config/dbm_priors_v1.json")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)

    base_cfg = EnsembleConfig()
    pos_events, neg_2023 = load_train_calibration_events(
        snapshot_dir=Path(args.snapshot_dir), config=base_cfg
    )
    train_2022 = [e for e in pos_events if e.year == 2022]
    val_2023 = [e for e in pos_events if e.year == 2023]
    print(
        f"Loaded TRAIN events: 2022={len(train_2022)}, 2023={len(val_2023)}, "
        f"2023_non_hit_ENLIL={len(neg_2023)}"
    )

    cal_cfg, fit_info = fit_priors_nelder_mead(train_2022, base_config=base_cfg, seed=args.seed)
    print(f"2022 fit info: {fit_info}")

    m_def = evaluate_ensemble(val_2023, base_cfg, non_hit_events=neg_2023, n_members=5000, seed=args.seed)
    m_cal = evaluate_ensemble(val_2023, cal_cfg, non_hit_events=neg_2023, n_members=5000, seed=args.seed)
    m_enlil = evaluate_enlil_baseline(val_2023, seed=args.seed)

    _print_eval("(a) Default Priors on 2023", m_def)
    _print_eval("(b) Calibrated Priors (fit 2022) on 2023", m_cal)
    print(f"\n--- (c) DONKI ENLIL Point Estimate on 2023 (n={m_enlil.n_events}, excluded_no_enlil={m_enlil.n_excluded_no_enlil}) ---")
    print(f"  MAE (h)        : {_fmt_ci(m_enlil.mae_h)}")
    print(f"  Median AE (h)  : {_fmt_ci(m_enlil.median_ae_h)}")
    print(f"  CRPS (h)       : {_fmt_ci(m_enlil.crps_h)}")

    if m_cal.crps_h[0] < m_def.crps_h[0]:
        print(
            f"\nCalibrated CRPS ({m_cal.crps_h[0]:.2f}h) < Default CRPS ({m_def.crps_h[0]:.2f}h): "
            "refitting on all 2022-2023..."
        )
        final_cfg, final_info = fit_priors_nelder_mead(pos_events, base_config=base_cfg, seed=args.seed)
        out = save_priors_config(final_cfg, final_info, Path(args.out_config))
        print(f"Saved {out}: {final_cfg.priors}, sigma_lon_deg={final_cfg.sigma_lon_deg:.2f}, info={final_info}")
    else:
        print(
            f"\nCalibrated CRPS ({m_cal.crps_h[0]:.2f}h) >= Default CRPS ({m_def.crps_h[0]:.2f}h): "
            "keeping default priors (no config frozen)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
