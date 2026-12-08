"""Registry of fetchable metrics and their Garmin API methods."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from garminconnect import Garmin


# Each metric maps to: (method_name, takes_date_arg)
# Methods that take a single date string as their first positional arg.
DAILY_METRICS: dict[str, str] = {
    "stats": "get_stats",
    "heart_rate": "get_heart_rates",
    "steps": "get_steps_data",
    "floors": "get_floors",
    "sleep": "get_sleep_data",
    "stress": "get_all_day_stress",
    "body_battery": "get_body_battery",
    "respiration": "get_respiration_data",
    "spo2": "get_spo2_data",
    "hrv": "get_hrv_data",
    "training_readiness": "get_training_readiness",
    "training_status": "get_training_status",
    "hydration": "get_hydration_data",
    "rhr": "get_rhr_day",
}


def fetch_metric(client: Garmin, metric: str, cdate: date) -> Any:
    """Fetch a single daily metric for a given date."""
    if metric not in DAILY_METRICS:
        raise ValueError(
            f"Unknown metric '{metric}'. Available: {', '.join(sorted(DAILY_METRICS))}"
        )
    method_name = DAILY_METRICS[metric]
    method = getattr(client, method_name)

    if metric == "body_battery":
        return method(cdate.isoformat(), cdate.isoformat())
    return method(cdate.isoformat())


def list_available() -> list[str]:
    """Return sorted list of available metric names."""
    return sorted(DAILY_METRICS)
