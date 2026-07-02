import os
import httpx
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CYCLING_TYPES = {"Ride", "VirtualRide", "EBikeRide", "MountainBikeRide", "GravelRide"}
METERS_PER_MILE = 1609.34
METERS_TO_FEET = 3.28084


async def _get_access_token():
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://www.strava.com/oauth/token",
            data={
                "client_id": os.environ["STRAVA_CLIENT_ID"],
                "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
                "refresh_token": os.environ["STRAVA_REFRESH_TOKEN"],
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        return resp.json()["access_token"]


async def get_recent_activities(per_page=100, days_back=90):
    token = await _get_access_token()
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    after_ts = int((now - timedelta(days=days_back)).timestamp())

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {token}"},
            params={"per_page": per_page, "after": after_ts},
        )
        resp.raise_for_status()
        return resp.json()


def filter_cycling(activities):
    return [a for a in activities if a.get("type") in CYCLING_TYPES]


def format_activity(a):
    dist_mi = a.get("distance", 0) / METERS_PER_MILE
    moving_time = a.get("moving_time", 1)
    avg_speed = round((dist_mi / (moving_time / 3600)), 1) if moving_time > 0 else 0
    return {
        "date": a.get("start_date_local", "")[:10],
        "name": a.get("name", ""),
        "type": a.get("type", ""),
        "miles": round(dist_mi, 1),
        "elevation_ft": round(a.get("total_elevation_gain", 0) * METERS_TO_FEET, 0),
        "duration_min": round(moving_time / 60, 1),
        "avg_speed_mph": avg_speed,
    }


async def get_weekly_miles():
    activities = await get_recent_activities(per_page=50, days_back=14)
    cycling = filter_cycling(activities)
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    monday = now - timedelta(days=now.weekday())
    monday = monday.replace(hour=0, minute=0, second=0, microsecond=0)

    week_miles = 0.0
    for a in cycling:
        date_str = a.get("start_date_local", "")[:10]
        try:
            act_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=tz)
        except ValueError:
            continue
        if act_date >= monday:
            week_miles += a.get("distance", 0) / METERS_PER_MILE

    return round(week_miles, 1)


async def get_recent_rides(limit=10):
    activities = await get_recent_activities(per_page=50, days_back=90)
    cycling = filter_cycling(activities)
    cycling.sort(key=lambda a: a.get("start_date_local", ""), reverse=True)
    return [format_activity(a) for a in cycling[:limit]]


async def get_activities_for_month(year, month):
    activities = await get_recent_activities(per_page=200, days_back=365)
    cycling = filter_cycling(activities)
    result = {}
    for a in cycling:
        date_str = a.get("start_date_local", "")[:10]
        if not date_str:
            continue
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            continue
        if d.year == year and d.month == month:
            day = d.day
            if day not in result:
                result[day] = []
            result[day].append(format_activity(a))
    return result


async def get_benchmark_history(benchmark_rides, days_back=365):
    activities = await get_recent_activities(per_page=200, days_back=days_back)
    cycling = filter_cycling(activities)
    cycling.sort(key=lambda a: a.get("start_date_local", ""), reverse=True)

    results = {}
    for bench in benchmark_rides:
        name_pattern = bench.get("name", "").lower()
        if not name_pattern:
            continue
        matches = []
        for a in cycling:
            act_name = a.get("name", "").lower()
            if name_pattern in act_name:
                dist_mi = a.get("distance", 0) / METERS_PER_MILE
                moving_time = a.get("moving_time", 1)
                avg_speed_mph = round((dist_mi / (moving_time / 3600)), 1) if moving_time > 0 else 0
                matches.append({
                    "date": a.get("start_date_local", "")[:10],
                    "name": a.get("name", ""),
                    "miles": round(dist_mi, 1),
                    "avg_speed_mph": avg_speed_mph,
                    "duration_min": round(moving_time / 60, 1),
                    "elevation_ft": round(a.get("total_elevation_gain", 0) * METERS_TO_FEET, 0),
                })
        if matches:
            results[bench["name"]] = matches
    return results


async def get_upcoming_events_from_strava(days_forward=30):
    token = await _get_access_token()
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)

    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(
                "https://www.strava.com/api/v3/clubs/joined_clubs",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code != 200:
                return []
            clubs = resp.json()
        except Exception:
            return []

        upcoming = []
        for club in clubs[:5]:
            try:
                events_resp = await client.get(
                    f"https://www.strava.com/api/v3/clubs/{club['id']}/group_events",
                    headers={"Authorization": f"Bearer {token}"},
                    params={"upcoming_only": "true"},
                )
                if events_resp.status_code == 200:
                    for event in events_resp.json():
                        upcoming.append({
                            "name": event.get("title", ""),
                            "date": event.get("date", ""),
                            "club": club.get("name", ""),
                        })
            except Exception:
                continue
        return upcoming
