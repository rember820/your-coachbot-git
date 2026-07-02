import json
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
BRIEFING_CACHE = os.path.join(DATA_DIR, "briefing_cache.json")
CHAT_HISTORY = os.path.join(DATA_DIR, "chat_history.json")
SEASON_DATA = os.path.join(DATA_DIR, "season_data.json")


def _read_json(path, default=None):
    if default is None:
        default = {}
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, default=str)


def get_briefing_cache(tz_name="America/New_York"):
    cache = _read_json(BRIEFING_CACHE, {})
    if not cache:
        return None
    tz = ZoneInfo(tz_name)
    cached_at = datetime.fromisoformat(cache.get("cached_at", "2000-01-01"))
    if cached_at.tzinfo is None:
        cached_at = cached_at.replace(tzinfo=tz)
    now = datetime.now(tz)
    if now - cached_at > timedelta(minutes=30):
        return None
    return cache


def set_briefing_cache(briefing_text, context_summary=""):
    tz = ZoneInfo("America/New_York")
    _write_json(BRIEFING_CACHE, {
        "briefing": briefing_text,
        "context_summary": context_summary,
        "cached_at": datetime.now(tz).isoformat(),
    })


def get_chat_history():
    return _read_json(CHAT_HISTORY, [])


def add_chat_message(role, content):
    history = get_chat_history()
    history.append({
        "role": role,
        "content": content,
        "timestamp": datetime.now(ZoneInfo("America/New_York")).isoformat(),
    })
    _write_json(CHAT_HISTORY, history)
    return history


def clear_chat_history():
    _write_json(CHAT_HISTORY, [])


def get_season_data():
    return _read_json(SEASON_DATA, {
        "weekly_mileage_goal": 0,
        "season_phase": "",
        "target_events": [],
        "notes": "",
        "benchmark_rides": [],
        "training_time_hours": 0,
        "rides_per_week": 0,
        "rider_type": "",
        "event_focus": [],
        "limitations": "",
        "training_preferences": "",
        "regular_group_rides": [],
        "updated_at": None,
    })


def set_season_data(data):
    data["updated_at"] = datetime.now(ZoneInfo("America/New_York")).isoformat()
    _write_json(SEASON_DATA, data)


def get_workout_library(directory=None):
    if directory is None:
        directory = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workout_library")
    workouts = []
    if not os.path.exists(directory):
        return workouts
    for fname in sorted(os.listdir(directory)):
        if not fname.endswith(".zwo"):
            continue
        fpath = os.path.join(directory, fname)
        workout = _parse_zwo(fpath, fname)
        workouts.append(workout)
    return workouts


def _parse_zwo(filepath, filename):
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(filepath)
        root = tree.getroot()
    except Exception:
        return {"filename": filename, "name": filename, "description": "", "duration": 0, "intervals": ""}

    name = root.findtext(".//name") or filename.replace(".zwo", "")
    description = root.findtext(".//description") or ""

    duration = 0
    workout = root.find(".//workout")
    if workout is not None:
        for child in workout:
            dur = child.get("duration")
            if dur:
                try:
                    duration += float(dur)
                except ValueError:
                    pass

    intervals = []
    if workout is not None:
        for child in workout:
            tag = child.tag
            if tag == "SteadyState":
                power = child.get("Power", "?")
                dur = child.get("duration", "?")
                intervals.append(f"Steady {power} FTP x{dur}s")
            elif tag == "IntervalsT":
                on_power = child.get("OnPower", "?")
                off_power = child.get("OffPower", "?")
                on_dur = child.get("OnDuration", "?")
                off_dur = child.get("OffDuration", "?")
                repeat = child.get("Repeat", "?")
                intervals.append(f"Intervals {on_power}/{off_power} FTP {on_dur}s/{off_dur}s x{repeat}")
            elif tag == "Warmup":
                intervals.append("Warmup")
            elif tag == "Cooldown":
                intervals.append("Cooldown")

    return {
        "filename": filename,
        "name": name,
        "description": description,
        "duration": int(duration),
        "intervals": "; ".join(intervals[:10]),
    }
