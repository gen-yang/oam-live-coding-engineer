"""
OAM ingestion pipeline — core processing module.

Loads satellite observations and tank metadata, computes volumes
from fill-level measurements, then builds a gap-filled daily
timeseries suitable for the client dashboard.

Usage
-----
    python pipeline/ingest.py
"""

from __future__ import annotations

import math
import pandas as pd
from pathlib import Path
from typing import Union


CONFIDENCE_THRESHOLD = 0.3


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------

def load_tanks(path: Union[str, Path]) -> pd.DataFrame:
    """Load tank metadata from CSV."""
    df = pd.read_csv(path)
    df["last_verified_at"] = pd.to_datetime(df["last_verified_at"], errors="coerce")
    return df


def load_observations(path: Union[str, Path]) -> pd.DataFrame:
    """Load satellite observations from CSV."""
    df = pd.read_csv(path)
    df["observed_at"] = pd.to_datetime(df["observed_at"])
    return df


# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def filter_low_confidence(
    df: pd.DataFrame,
    threshold: float = CONFIDENCE_THRESHOLD,
) -> pd.DataFrame:
    """Drop observations whose confidence_score is below *threshold*."""
    before = len(df)
    df = df[df["confidence_score"] >= threshold]
    after = len(df)
    print(f"[filter] dropped {before - after} low-confidence observations ({after} remaining)")
    return df


# ---------------------------------------------------------------------------
# Enrichment
# ---------------------------------------------------------------------------

def enrich_with_tank_metadata(
    observations: pd.DataFrame,
    tanks: pd.DataFrame,
) -> pd.DataFrame:
    """Join observations onto tank metadata to get dimensional data."""
    enriched = observations.merge(tanks, on=["site_id", "tank_id"], how="inner")
    return enriched


# ---------------------------------------------------------------------------
# Volume computation
# ---------------------------------------------------------------------------

def compute_volume(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute volume_m3 from fill_level_pct and tank dimensions.

        volume_m3 = pi * (tank_diameter_m / 2)^2 * max_height_m * fill_level_pct / 100

    Rows without a fill-level measurement (e.g. cloud cover) are left as null.
    """
    df["volume_m3"] = None

    mask = (
        df["fill_level_pct"].notna()
        & df["tank_diameter_m"].notna()
        & df["max_height_m"].notna()
    )

    for idx in df[mask].index:
        fill = df.at[idx, "fill_level_pct"] / 100
        r = df.at[idx, "tank_diameter_m"] / 2
        h = df.at[idx, "max_height_m"]
        df.at[idx, "volume_m3"] = round(math.pi * r ** 2 * h * fill, 1)

    return df


# ---------------------------------------------------------------------------
# Gap-filling
# ---------------------------------------------------------------------------

def build_daily_timeseries(df: pd.DataFrame) -> pd.DataFrame:
    """
    For each tank, create one row per calendar day between the first and last
    observation, forward-filling volume_m3 on days without an image.

    Returns columns: site_id, tank_id, date, volume_m3, is_interpolated
    """
    results = []

    for (site_id, tank_id), group in df.groupby(["site_id", "tank_id"]):
        group = group.sort_values("observed_at").set_index("observed_at")

        daily_index = pd.date_range(
            start=group.index.min(),
            end=group.index.max(),
            freq="D",
        )

        daily = group[["volume_m3"]].reindex(daily_index)
        daily["is_interpolated"] = daily["volume_m3"].isna()
        daily["volume_m3"] = daily["volume_m3"].ffill()

        daily["site_id"] = site_id
        daily["tank_id"] = tank_id
        daily = daily.reset_index().rename(columns={"index": "date"})

        results.append(daily[["site_id", "tank_id", "date", "volume_m3", "is_interpolated"]])

    if not results:
        return pd.DataFrame(columns=["site_id", "tank_id", "date", "volume_m3", "is_interpolated"])

    return pd.concat(results, ignore_index=True)


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------

def run_pipeline(
    tanks_path: Union[str, Path] = "data/tanks.csv",
    observations_path: Union[str, Path] = "data/observations.csv",
) -> pd.DataFrame:
    """Run the full pipeline and return a gap-filled daily timeseries."""
    tanks = load_tanks(tanks_path)
    observations = load_observations(observations_path)

    observations = filter_low_confidence(observations)
    enriched = enrich_with_tank_metadata(observations, tanks)
    enriched = compute_volume(enriched)
    timeseries = build_daily_timeseries(enriched)

    return timeseries


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    tanks_path = sys.argv[1] if len(sys.argv) > 1 else "data/tanks.csv"
    obs_path = sys.argv[2] if len(sys.argv) > 2 else "data/observations.csv"

    result = run_pipeline(tanks_path, obs_path)
    print(result.to_string(index=False))
    print(f"\nTotal rows: {len(result)}")
    print(f"Interpolated: {result['is_interpolated'].sum()}")
