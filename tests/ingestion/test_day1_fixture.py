from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.ingestion.loader import (
    EndpointUnavailableError,
    load_dataset,
    query_cme_analyses,
    query_cmes,
    query_flares,
    query_ips,
)

DAY1_DIR = Path("data/snapshots/day1")
DAY1_FILE = "day1_fixture.json"


def test_day1_fixture_offline_as_of_filtering(monkeypatch):
    monkeypatch.setenv("HELIOS_OFFLINE", "1")
    kwargs = {"snapshot_dir": DAY1_DIR, "snapshot_filename": DAY1_FILE}

    # Just before Nov 15 analysis submission_time (16:47:00Z): CME present, analysis absent
    t1 = datetime(2023, 11, 15, 16, 46, 59, tzinfo=timezone.utc)
    assert len(query_cmes(as_of=t1, **kwargs)) == 1
    assert query_cme_analyses(as_of=t1, **kwargs) == []
    assert query_ips(as_of=t1, **kwargs) == []

    # After analysis submission (16:47:00Z) but before Enlil completion (16:57:00Z)
    t2 = datetime(2023, 11, 15, 16, 50, 0, tzinfo=timezone.utc)
    a2 = query_cme_analyses(as_of=t2, cme_id="2023-11-15T06:36:00-CME-001", **kwargs)
    assert len(a2) == 2
    assert all(a.enlil_list == [] for a in a2)

    # After Enlil completion (16:57:00Z): non-Earth Enlil run visible with is_earth_associated=False
    t3 = datetime(2023, 11, 15, 17, 0, 0, tzinfo=timezone.utc)
    a3 = query_cme_analyses(as_of=t3, cme_id="2023-11-15T06:36:00-CME-001", **kwargs)
    enlils_15 = [e for a in a3 for e in a.enlil_list]
    assert len(enlils_15) == 1
    assert enlils_15[0].is_earth_associated is False

    # Just before Nov 22 analysis submission_time (17:30:00Z): Nov 22 analysis absent
    t4 = datetime(2023, 11, 23, 17, 29, 59, tzinfo=timezone.utc)
    assert query_cme_analyses(as_of=t4, cme_id="2023-11-22T21:36:00-CME-001", **kwargs) == []

    # At Nov 22 analysis submission_time (17:30:00Z): 2 Earth-associated Enlil runs visible
    t5 = datetime(2023, 11, 23, 17, 30, 0, tzinfo=timezone.utc)
    a5 = query_cme_analyses(as_of=t5, cme_id="2023-11-22T21:36:00-CME-001", **kwargs)
    enlils_22 = [e for a in a5 for e in a.enlil_list]
    assert len(enlils_22) == 2
    assert all(e.is_earth_associated is True for e in enlils_22)

    # Before observed shocks / IPS submission_times: no IPS shocks visible
    t6 = datetime(2023, 11, 25, 0, 0, 0, tzinfo=timezone.utc)
    assert query_ips(as_of=t6, **kwargs) == []

    # After Earth IPS submission (Nov 29 14:55Z) but before STEREO A (Nov 29 16:34Z) and Mars (Dec 08)
    t7 = datetime(2023, 11, 29, 15, 0, 0, tzinfo=timezone.utc)
    ips_7 = query_ips(as_of=t7, **kwargs)
    assert [s.location for s in ips_7] == ["Earth"]

    # After all IPS submission_times (Dec 09): all 3 shocks visible, FLR still raises EndpointUnavailableError
    t8 = datetime(2023, 12, 9, 0, 0, 0, tzinfo=timezone.utc)
    ds = load_dataset(as_of=t8, **kwargs)
    assert len(ds.cmes or []) == 2
    assert len(ds.ips or []) == 3
    with pytest.raises(EndpointUnavailableError, match="FLR"):
        query_flares(as_of=t8, **kwargs)
