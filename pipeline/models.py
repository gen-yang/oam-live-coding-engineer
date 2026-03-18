"""
Data models for the OAM (Oil & Gas Asset Monitoring) pipeline.

These dataclasses represent the two core entities in our system:
  - Tank        : static metadata about a monitored storage tank
  - Observation : a single measurement derived from one satellite image
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class Tank:
    """
    Static reference data for a floating-roof oil storage tank.

    Dimensions come from two sources:
      - "surveyed"  : physically measured on-site, high confidence
      - "estimated" : inferred from satellite imagery, lower confidence
    """

    site_id: str
    tank_id: str
    latitude: float
    longitude: float
    tank_diameter_m: Optional[float]
    max_height_m: Optional[float]
    max_volume_m3: Optional[float]
    roof_type: str                        # always "floating_roof" in this dataset
    data_source: str                      # "surveyed" | "estimated"
    last_verified_at: Optional[date]


@dataclass
class Observation:
    """
    A single measurement for one tank, derived from one satellite image.

    Fields
    ------
    site_id          : foreign key to Tank.site_id
    tank_id          : foreign key to Tank.tank_id
    observed_at      : date the satellite image was captured
    fill_level_pct   : percentage fill [0-100] estimated from the image (None when cloud-covered)
    volume_m3        : computed volume in cubic metres (None until computed by pipeline)
    confidence_score : model confidence [0.0-1.0]; values below LOW_CONFIDENCE_THRESHOLD
                       indicate the measurement is unreliable (cloud cover, sun angle, etc.)
    image_id         : unique identifier of the source satellite image
    """

    site_id: str
    tank_id: str
    observed_at: date
    fill_level_pct: Optional[float]
    volume_m3: Optional[float]
    confidence_score: Optional[float]
    image_id: str

    LOW_CONFIDENCE_THRESHOLD: float = field(default=0.3, init=False, repr=False)

    @property
    def is_reliable(self) -> bool:
        """Return True when confidence is above the threshold."""
        if self.confidence_score is None:
            return False
        return self.confidence_score >= self.LOW_CONFIDENCE_THRESHOLD
