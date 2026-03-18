"""
Tests for pipeline/ingest.py

Run with:  pytest tests/ -v
"""

import math
import pytest
import pandas as pd
from io import StringIO

from pipeline.ingest import (
    filter_low_confidence,
    enrich_with_tank_metadata,
    compute_volume,
    build_daily_timeseries,
    CONFIDENCE_THRESHOLD,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_observations() -> pd.DataFrame:
    data = """site_id,tank_id,observed_at,fill_level_pct,confidence_score,image_id
site_paris,TK-P01,2024-01-03,45.4,0.74,IMG-001
site_paris,TK-P01,2024-01-06,44.4,0.72,IMG-002
site_paris,TK-P01,2024-01-14,,0.097,IMG-003
site_paris,TK-P01,2024-01-20,42.6,0.90,IMG-004
site_rome,TK-R01,2024-01-05,67.6,0.88,IMG-005
site_rome,TK-R01,2024-01-18,,0.15,IMG-006
"""
    df = pd.read_csv(StringIO(data))
    df["observed_at"] = pd.to_datetime(df["observed_at"])
    return df


@pytest.fixture
def sample_tanks() -> pd.DataFrame:
    data = """site_id,tank_id,latitude,longitude,tank_diameter_m,max_height_m,max_volume_m3,roof_type,data_source,last_verified_at
site_paris,TK-P01,48.8566,2.3522,22.0,14.5,5575.0,floating_roof,surveyed,2024-01-15
site_rome,TK-R01,41.9028,12.4964,30.0,18.0,12723.0,floating_roof,surveyed,2023-11-20
"""
    df = pd.read_csv(StringIO(data))
    df["last_verified_at"] = pd.to_datetime(df["last_verified_at"])
    return df


# ---------------------------------------------------------------------------
# filter_low_confidence
# ---------------------------------------------------------------------------

class TestFilterLowConfidence:

    def test_removes_rows_below_threshold(self, sample_observations):
        filtered = filter_low_confidence(sample_observations)
        assert all(filtered["confidence_score"] >= CONFIDENCE_THRESHOLD)

    def test_keeps_rows_at_threshold(self):
        df = pd.DataFrame({
            "confidence_score": [CONFIDENCE_THRESHOLD, CONFIDENCE_THRESHOLD + 0.01],
            "tank_id": ["A", "B"],
        })
        result = filter_low_confidence(df)
        assert len(result) == 2

    def test_returns_empty_when_all_low(self):
        df = pd.DataFrame({
            "confidence_score": [0.1, 0.2, 0.05],
            "tank_id": ["A", "B", "C"],
        })
        result = filter_low_confidence(df)
        assert len(result) == 0


# ---------------------------------------------------------------------------
# enrich_with_tank_metadata
# ---------------------------------------------------------------------------

class TestEnrichWithTankMetadata:

    def test_join_adds_dimensional_columns(self, sample_observations, sample_tanks):
        filtered = filter_low_confidence(sample_observations)
        enriched = enrich_with_tank_metadata(filtered, sample_tanks)
        assert "tank_diameter_m" in enriched.columns
        assert "max_height_m" in enriched.columns

    def test_row_count_preserved(self, sample_observations, sample_tanks):
        """All observations for known tanks should survive the join."""
        filtered = filter_low_confidence(sample_observations)
        enriched = enrich_with_tank_metadata(filtered, sample_tanks)
        assert len(enriched) == len(filtered)


# ---------------------------------------------------------------------------
# compute_volume
# ---------------------------------------------------------------------------

class TestComputeVolume:

    def test_computes_volume_from_fill_level(self):
        df = pd.DataFrame({
            "fill_level_pct": [50.0],
            "tank_diameter_m": [20.0],
            "max_height_m": [10.0],
        })
        result = compute_volume(df)
        expected_vol = round(math.pi * 10.0 ** 2 * 10.0 * 0.5, 1)
        assert result.at[0, "volume_m3"] == pytest.approx(expected_vol, rel=1e-3)

    def test_leaves_null_when_fill_level_missing(self):
        df = pd.DataFrame({
            "fill_level_pct": [None],
            "tank_diameter_m": [20.0],
            "max_height_m": [10.0],
        })
        result = compute_volume(df)
        assert pd.isna(result.at[0, "volume_m3"])


# ---------------------------------------------------------------------------
# build_daily_timeseries
# ---------------------------------------------------------------------------

class TestBuildDailyTimeseries:

    def _make_obs(self, dates_and_volumes):
        return pd.DataFrame({
            "site_id": ["site_test"] * len(dates_and_volumes),
            "tank_id": ["TK-X01"] * len(dates_and_volumes),
            "observed_at": pd.to_datetime([d for d, _ in dates_and_volumes]),
            "volume_m3": [v for _, v in dates_and_volumes],
        })

    def test_daily_rows_span_full_range(self):
        obs = self._make_obs([("2024-01-01", 1000.0), ("2024-01-05", 1200.0)])
        result = build_daily_timeseries(obs)
        assert len(result) == 5

    def test_gap_days_are_marked_interpolated(self):
        obs = self._make_obs([("2024-01-01", 1000.0), ("2024-01-04", 1200.0)])
        result = build_daily_timeseries(obs)
        interpolated = result[result["is_interpolated"]]
        assert len(interpolated) == 2

    def test_forward_fill_uses_last_known_value(self):
        obs = self._make_obs([("2024-01-01", 1000.0), ("2024-01-03", 1500.0)])
        result = build_daily_timeseries(obs)
        jan_2 = result[result["date"] == pd.Timestamp("2024-01-02")].iloc[0]
        assert jan_2["volume_m3"] == 1000.0

    def test_empty_input_returns_empty_dataframe(self):
        empty = pd.DataFrame(columns=["site_id", "tank_id", "observed_at", "volume_m3"])
        result = build_daily_timeseries(empty)
        assert len(result) == 0

    def test_multiple_tanks_handled_independently(self):
        obs = pd.DataFrame({
            "site_id": ["s", "s"],
            "tank_id": ["T1", "T2"],
            "observed_at": pd.to_datetime(["2024-01-01", "2024-01-01"]),
            "volume_m3": [1000.0, 2000.0],
        })
        result = build_daily_timeseries(obs)
        assert set(result["tank_id"]) == {"T1", "T2"}
