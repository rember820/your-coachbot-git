import os
import httpx
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BASE_URL = "https://intervals.icu/api/v1/athlete"


def _auth():
    return httpx.BasicAuth(username="API", password=os.environ["INTERVALS_API_KEY"])


def _athlete_url(path=""):
    athlete_id = os.environ["INTERVALS_ATHLETE_ID"]
    return f"{BASE_URL}/{athlete_id}{path}"


async def get_athlete_profile():
    async with httpx.AsyncClient() as client:
        resp = await client.get(_athlete_url(), auth=_auth())
        resp.raise_for_status()
        return resp.json()


def extract_ftp(profile):
    for sport in profile.get("sportSettings", []):
        if sport.get("type") == "Ride":
            return sport.get("ftp")
    return None


async def get_wellness(oldest=None, newest=None):
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    if not newest:
        newest = now.strftime("%Y-%m-%d")
    if not oldest:
        oldest = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            _athlete_url(f"/wellness?oldest={oldest}&newest={newest}"),
            auth=_auth(),
        )
        resp.raise_for_status()
        return resp.json()


async def get_activities(oldest=None, newest=None):
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    if not newest:
        newest = now.strftime("%Y-%m-%d")
    if not oldest:
        oldest = (now - timedelta(days=90)).strftime("%Y-%m-%d")
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            _athlete_url(f"/activities?oldest={oldest}&newest={newest}"),
            auth=_auth(),
        )
        resp.raise_for_status()
        return resp.json()


async def get_power_curves():
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    end = now.strftime("%Y-%m-%d")
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            _athlete_url(f"/power-curves?start=2020-01-01&end={end}&type=Ride"),
            auth=_auth(),
        )
        resp.raise_for_status()
        return resp.json()


async def get_fitness_metrics():
    profile = await get_athlete_profile()
    ftp = extract_ftp(profile)
    wellness = await get_wellness()
    activities = await get_activities()

    latest_wellness = wellness[-1] if wellness else {}
    latest_activity = None
    for a in sorted(activities, key=lambda x: x.get("start_date", ""), reverse=True):
        if a.get("type", "") in ("Ride", "VirtualRide"):
            latest_activity = a
            break

    return {
        "ftp": ftp,
        "hrv": latest_wellness.get("hrv"),
        "resting_hr": latest_wellness.get("restingHR"),
        "sleep_score": latest_wellness.get("sleepScore"),
        "ctl": latest_activity.get("ctl") if latest_activity else None,
        "atl": latest_activity.get("atl") if latest_activity else None,
        "tsb": latest_activity.get("tsb") if latest_activity else None,
    }


async def add_calendar_event(name, start_date_local, event_type="Ride"):
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            _athlete_url("/events"),
            auth=_auth(),
            json={
                "start_date_local": start_date_local,
                "name": name,
                "type": event_type,
            },
        )
        resp.raise_for_status()
        return resp.json()


async def get_events(oldest=None, newest=None):
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    if not newest:
        newest = (now + timedelta(days=90)).strftime("%Y-%m-%d")
    if not oldest:
        oldest = now.strftime("%Y-%m-%d")
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            _athlete_url(f"/events?oldest={oldest}&newest={newest}"),
            auth=_auth(),
        )
        resp.raise_for_status()
        return resp.json()
