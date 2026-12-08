"""Load and structure activity data from the local store."""

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR

# Garmin official parentTypeId -> top-level store directory name
PARENT_TYPE_MAP: dict[int, str] = {
    1: "running",
    2: "cycling",
    3: "hiking",
    4: "other",
    9: "walking",
    26: "swimming",
    29: "fitness_equipment",
    89: "multi_sport",
    108: "steps",
    144: "diving",
    157: "safety",
    165: "winter_sports",
    199: "para_sports",
    206: "team_sports",
    219: "racket_sports",
    228: "water_sports",
}

# Canonical user-facing sport metadata: key -> (display label, primary metric mode)
# metric_mode: "pace" (min/km), "speed" (km/h), "elevation" (m + km), "duration" (h:mm + load)
SPORT_META: dict[str, tuple[str, str]] = {
    "running": ("Running", "pace"),
    "cycling": ("Cycling", "speed"),
    "hiking": ("Hiking & Mountaineering", "elevation"),
    "walking": ("Walking", "pace"),
    "climbing": ("Climbing", "duration"),
    "skiing": ("Skiing & Winter", "speed"),
    "swimming": ("Swimming", "pace"),
    "strength": ("Strength & Cardio", "duration"),
    "diving": ("Diving", "duration"),
    "mindfulness": ("Yoga & Mindfulness", "duration"),
    "water_sports": ("Water Sports", "speed"),
    "racket_sports": ("Racket Sports", "duration"),
    "team_sports": ("Team Sports", "duration"),
    "multi_sport": ("Multi-Sport", "duration"),
    "other": ("Other", "duration"),
}

_SUBTYPE_TO_SPORT: dict[str, str] = {
    # Running
    "running": "running",
    "trail_running": "running",
    "treadmill_running": "running",
    "track_running": "running",
    "street_running": "running",
    "ultra_run": "running",
    "virtual_run": "running",
    "obstacle_run": "running",
    "indoor_running": "running",
    # Cycling
    "cycling": "cycling",
    "gravel_cycling": "cycling",
    "mountain_biking": "cycling",
    "road_biking": "cycling",
    "indoor_cycling": "cycling",
    "virtual_ride": "cycling",
    "cyclocross": "cycling",
    "downhill_biking": "cycling",
    "recumbent_cycling": "cycling",
    "track_cycling": "cycling",
    "e_bike_fitness": "cycling",
    "e_bike_mountain": "cycling",
    "bmx": "cycling",
    "hand_cycling": "cycling",
    # Hiking & Mountaineering
    "hiking": "hiking",
    "mountaineering": "hiking",
    # Walking
    "walking": "walking",
    "casual_walking": "walking",
    "speed_walking": "walking",
    # Climbing
    "indoor_climbing": "climbing",
    "bouldering": "climbing",
    "rock_climbing": "climbing",
    "floor_climbing": "climbing",
    "stair_climbing": "climbing",
    # Skiing & Winter
    "winter_sports": "skiing",
    "resort_skiing": "skiing",
    "backcountry_skiing": "skiing",
    "resort_snowboarding": "skiing",
    "backcountry_snowboarding": "skiing",
    "cross_country_skiing_ws": "skiing",
    "skate_skiing_ws": "skiing",
    "snow_shoe_ws": "skiing",
    # Swimming
    "swimming": "swimming",
    "lap_swimming": "swimming",
    "open_water_swimming": "swimming",
    # Strength & Fitness
    "strength_training": "strength",
    "fitness_equipment": "strength",
    "indoor_cardio": "strength",
    "hiit": "strength",
    "elliptical": "strength",
    "indoor_rowing": "strength",
    "rowing": "strength",
    "pilates": "strength",
    # Diving
    "diving": "diving",
    "single_gas_diving": "diving",
    "multi_gas_diving": "diving",
    "apnea_diving": "diving",
    "apnea_hunting": "diving",
    "gauge_diving": "diving",
    "ccr_diving": "diving",
    # Mindfulness
    "yoga": "mindfulness",
    "meditation": "mindfulness",
    "breathwork": "mindfulness",
}


def store_bucket_for_activity(summary: dict) -> str:
    """Return the store directory name under ``activities/`` for a Garmin summary dict."""
    atype = summary.get("activityType") or {}
    pid = atype.get("parentTypeId")
    key = str(atype.get("typeKey") or "other").strip() or "other"
    if isinstance(pid, int) and pid in PARENT_TYPE_MAP:
        return PARENT_TYPE_MAP[pid]
    return key


def sport_category(activity_type_key: str) -> str:
    """Map a Garmin activityType.typeKey (e.g. 'gravel_cycling') to a sport group ('cycling')."""
    key = (activity_type_key or "other").strip().lower()
    if key in _SUBTYPE_TO_SPORT:
        return _SUBTYPE_TO_SPORT[key]
    if "run" in key:
        return "running"
    if "cycl" in key or "bik" in key:
        return "cycling"
    if "ski" in key or "snowboard" in key:
        return "skiing"
    if "climb" in key or "boulder" in key:
        return "climbing"
    if "swim" in key:
        return "swimming"
    if "div" in key:
        return "diving"
    if "walk" in key:
        return "walking"
    if "hik" in key or "mountain" in key:
        return "hiking"
    return key or "other"


def sport_label(sport_key: str) -> str:
    """Human-readable label for a sport key or Garmin subtype key."""
    if sport_key in SPORT_META:
        return SPORT_META[sport_key][0]
    return sport_key.replace("_", " ").title()


def sport_metric_mode(sport_key: str) -> str:
    """Return primary metric display mode: 'pace', 'speed', 'elevation', or 'duration'."""
    if sport_key in SPORT_META:
        return SPORT_META[sport_key][1]
    return "duration"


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
            avg_cadence=(
                dto.get("averageRunCadence")
                or dto.get("averageBikeCadence")
                or dto.get("averageSwimCadence")
            ),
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
    store_type: str | None = None
    laps: list[Lap] = field(default_factory=list)
    hr_zones_seconds: dict[int, float] = field(default_factory=dict)
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def sport(self) -> str:
        return sport_category(self.activity_type)

    @property
    def distance_km(self) -> float:
        return self.distance_m / 1000

    @property
    def speed_kmh(self) -> float | None:
        if self.distance_m <= 0 or self.duration_s <= 0:
            return None
        return self.distance_km / (self.duration_s / 3600)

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
            avg_cadence=(
                summary.get("averageRunningCadenceInStepsPerMinute")
                or summary.get("averageBikingCadenceInRevPerMinute")
                or summary.get("averageSwimCadenceInStrokesPerMinute")
            ),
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


def list_activity_types(base: Path = DEFAULT_DATA_DIR) -> list[str]:
    """Return sorted activity type directory names present under ``<base>/activities/``."""
    root = Path(base) / "activities"
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir() if d.is_dir())


def _load_from_dir(
    store_dir: str,
    base: Path,
    from_date: date | None,
    to_date: date | None,
) -> list[Activity]:
    activities_dir = Path(base) / "activities" / store_dir
    if not activities_dir.is_dir():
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
            try:
                splits = json.loads(splits_path.read_text())
                if isinstance(splits, dict):
                    laps = [Lap.from_lap_dto(lap) for lap in splits.get("lapDTOs") or []]
            except ValueError:
                laps = []

        activity = Activity.from_summary(summary, laps=laps)
        activity.store_type = store_dir

        if from_date and activity.date < from_date:
            continue
        if to_date and activity.date > to_date:
            continue

        activities.append(activity)
    return activities


def load_activities(
    activity_type: str = "running",
    base: Path = DEFAULT_DATA_DIR,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Activity]:
    """Load stored activities, optionally filtered by type/sport and date.

    ``activity_type`` may be:
    - a store directory name (e.g. ``"running"``, ``"cycling"``),
    - ``"all"`` to load across every stored sport directory,
    - a comma-separated list of types/sports (e.g. ``"running,cycling"``), or
    - a canonical sport category or Garmin subtype (e.g. ``"skiing"``,
      ``"climbing"``, ``"gravel_cycling"``) when no matching directory exists.
    """
    base = Path(base)
    raw_types = [t.strip() for t in str(activity_type or "running").split(",") if t.strip()]
    if not raw_types:
        return []

    stored_dirs = set(list_activity_types(base))
    by_id: dict[str, Activity] = {}

    if any(t.lower() == "all" for t in raw_types):
        for dname in sorted(stored_dirs):
            for act in _load_from_dir(dname, base, from_date, to_date):
                by_id[act.id] = act
    else:
        direct = [t for t in raw_types if t in stored_dirs]
        filtered = [t.lower() for t in raw_types if t not in stored_dirs]
        for dname in direct:
            for act in _load_from_dir(dname, base, from_date, to_date):
                by_id[act.id] = act
        if filtered:
            wanted = set(filtered)
            for dname in sorted(stored_dirs):
                for act in _load_from_dir(dname, base, from_date, to_date):
                    if act.sport in wanted or act.activity_type.lower() in wanted:
                        by_id[act.id] = act

    activities = list(by_id.values())
    activities.sort(key=lambda a: a.start_time)
    return activities
