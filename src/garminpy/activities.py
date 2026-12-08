"""Load and structure activity data from the local store."""

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR


@dataclass
class Lap:
    index: int
    distance_m: float | None
    duration_s: float | None
    moving_duration_s: float | None
    pace_min_per_km: float | None
    avg_hr: float | None
    max_hr: float | None
    avg_cadence: float | None
    avg_power: float | None
    elevation_gain: float | None
    elevation_loss: float | None
    avg_stride_length: float | None
    ground_contact_time: float | None
    vertical_oscillation: float | None

    @classmethod
    def from_lap_dto(cls, dto: dict) -> "Lap":
        dist = dto.get("distance")
        dur = dto.get("duration")
        pace = (dur / 60) / (dist / 1000) if dist and dur and dist > 0 else None
        return cls(
            index=dto.get("lapIndex", 0),
            distance_m=dist,
            duration_s=dur,
            moving_duration_s=dto.get("movingDuration"),
            pace_min_per_km=pace,
            avg_hr=dto.get("averageHR"),
            max_hr=dto.get("maxHR"),
            avg_cadence=dto.get("averageRunCadence"),
            avg_power=dto.get("averagePower"),
            elevation_gain=dto.get("elevationGain"),
            elevation_loss=dto.get("elevationLoss"),
            avg_stride_length=dto.get("strideLength"),
            ground_contact_time=dto.get("groundContactTime"),
            vertical_oscillation=dto.get("verticalOscillation"),
        )


@dataclass
class Activity:
    id: str
    name: str
    activity_type: str
    date: date
    start_time: datetime
    distance_m: float
    duration_s: float
    moving_duration_s: float | None
    elevation_gain: float | None
    elevation_loss: float | None
    avg_hr: float | None
    max_hr: float | None
    avg_cadence: float | None
    avg_power: float | None
    norm_power: float | None
    avg_stride_length: float | None
    avg_ground_contact_time: float | None
    avg_vertical_oscillation: float | None
    avg_vertical_ratio: float | None
    calories: float | None
    vo2max: float | None
    training_effect_aerobic: float | None
    training_effect_anaerobic: float | None
    training_load: float | None
    location: str | None
    start_time_gmt: datetime | None = None
    laps: list[Lap] = field(default_factory=list)
    hr_zones_seconds: dict[int, float] = field(default_factory=dict)
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def distance_km(self) -> float:
        return self.distance_m / 1000

    @property
    def pace_min_per_km(self) -> float | None:
        if self.distance_m <= 0:
            return None
        return (self.duration_s / 60) / (self.distance_m / 1000)

    @property
    def moving_pace_min_per_km(self) -> float | None:
        if not self.moving_duration_s or self.distance_m <= 0:
            return None
        return (self.moving_duration_s / 60) / (self.distance_m / 1000)

    @property
    def duration_min(self) -> float:
        return self.duration_s / 60

    @classmethod
    def from_summary(cls, summary: dict, laps: list[Lap] | None = None) -> "Activity":
        top = summary
        dto = summary.get("summaryDTO")
        if isinstance(dto, dict):
            # summaryDTO fields are a fallback for anything missing at top level
            summary = {**dto, **{k: v for k, v in top.items() if v is not None and k != "summaryDTO"}}
        start = datetime.fromisoformat(str(summary["startTimeLocal"]))
        gmt = None
        if summary.get("startTimeGMT"):
            try:
                gmt = datetime.fromisoformat(str(summary["startTimeGMT"]))
            except ValueError:
                gmt = None
        hr_zones = {}
        for i in range(1, 6):
            val = summary.get(f"hrTimeInZone_{i}")
            if val is not None:
                hr_zones[i] = val

        return cls(
            id=str(summary["activityId"]),
            name=summary.get("activityName", ""),
            activity_type=((summary.get("activityType") or {}).get("typeKey") or "unknown"),
            date=start.date(),
            start_time=start,
            distance_m=summary.get("distance", 0) or 0,
            duration_s=summary.get("duration", 0) or 0,
            moving_duration_s=summary.get("movingDuration"),
            elevation_gain=summary.get("elevationGain"),
            elevation_loss=summary.get("elevationLoss"),
            avg_hr=summary.get("averageHR"),
            max_hr=summary.get("maxHR"),
            avg_cadence=summary.get("averageRunningCadenceInStepsPerMinute"),
            avg_power=summary.get("avgPower"),
            norm_power=summary.get("normPower"),
            avg_stride_length=summary.get("avgStrideLength"),
            avg_ground_contact_time=summary.get("avgGroundContactTime"),
            avg_vertical_oscillation=summary.get("avgVerticalOscillation"),
            avg_vertical_ratio=summary.get("avgVerticalRatio"),
            calories=summary.get("calories"),
            vo2max=summary.get("vO2MaxValue"),
            training_effect_aerobic=summary.get("aerobicTrainingEffect"),
            training_effect_anaerobic=summary.get("anaerobicTrainingEffect"),
            training_load=summary.get("activityTrainingLoad"),
            location=summary.get("locationName"),
            start_time_gmt=gmt,
            laps=laps or [],
            hr_zones_seconds=hr_zones,
            raw=summary,
        )


def format_pace(pace: float | None) -> str:
    """Format pace as M:SS/km."""
    if pace is None:
        return "-"
    mins = int(pace)
    secs = int((pace - mins) * 60)
    return f"{mins}:{secs:02d}"


def format_duration(seconds: float) -> str:
    """Format seconds as H:MM:SS or MM:SS."""
    total = int(seconds)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def load_activities(
    activity_type: str = "running",
    base: Path = DEFAULT_DATA_DIR,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Activity]:
    """Load all stored activities of a given type, optionally filtered by date."""
    activities_dir = base / "activities" / activity_type
    if not activities_dir.exists():
        return []

    activities = []
    for act_dir in sorted(activities_dir.iterdir()):
        if not act_dir.is_dir():
            continue
        summary_path = act_dir / "summary.json"
        if not summary_path.exists():
            continue

        summary = json.loads(summary_path.read_text())

        # Load laps if available
        laps = []
        splits_path = act_dir / "splits.json"
        if splits_path.exists():
            splits = json.loads(splits_path.read_text())
            laps = [Lap.from_lap_dto(lap) for lap in splits.get("lapDTOs", [])]

        activity = Activity.from_summary(summary, laps=laps)

        if from_date and activity.date < from_date:
            continue
        if to_date and activity.date > to_date:
            continue

        activities.append(activity)

    activities.sort(key=lambda a: a.start_time)
    return activities
