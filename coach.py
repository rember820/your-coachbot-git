import os
import json
import anthropic
from datetime import datetime
from zoneinfo import ZoneInfo

from data.files import get_chat_history, add_chat_message, get_season_data
from integrations.intervals import get_fitness_metrics, get_events
from integrations.strava import get_recent_rides, get_weekly_miles, get_benchmark_history, get_upcoming_events_from_strava
from integrations.weather import get_tomorrow_weather

CALENDAR_TOOL = {
    "name": "add_to_calendar",
    "description": "Add an event to the athlete's training calendar on intervals.icu. Use this when the user mentions scheduling a race, event, group ride, or any planned activity.",
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Name of the event (e.g. 'Century Ride', 'Tuesday Group Ride', 'Local criterium')"
            },
            "start_date_local": {
                "type": "string",
                "description": "Date in YYYY-MM-DD format"
            },
            "type": {
                "type": "string",
                "enum": ["Race", "Ride", "Note"],
                "description": "Type of event"
            }
        },
        "required": ["name", "start_date_local", "type"]
    }
}


def _build_system_prompt(context):
    season = get_season_data()
    benchmarks = season.get("benchmark_rides", [])
    benchmark_text = ""
    if benchmarks:
        benchmark_text = "\n\nBenchmark rides (recurring weekly social rides used as fitness markers — track avg speed over time):\n"
        for b in benchmarks:
            benchmark_text += f"- {b.get('name', '?')}"
            if b.get('day'):
                benchmark_text += f" ({b['day']})"
            if b.get('distance'):
                benchmark_text += f", ~{b['distance']}mi"
            if b.get('description'):
                benchmark_text += f": {b['description']}"
            benchmark_text += "\n"

    group_rides = season.get("regular_group_rides", [])
    group_text = ""
    if group_rides:
        group_text = "\nRegular group rides:\n"
        for g in group_rides:
            group_text += f"- {g.get('name', '?')}"
            if g.get('day'):
                group_text += f" ({g['day']})"
            if g.get('description'):
                group_text += f": {g['description']}"
            group_text += "\n"

    return f"""You are a personal cycling coach AI assistant. You are coaching an athlete through their season.

Training philosophy: Consistent volume builds fitness. Intensity should be periodized. Recovery is part of training. Listen to HRV and resting HR trends — if they drop, back off. Benchmark rides are key fitness indicators — compare avg speed across weeks to track progress.

Athlete profile:
- Rider type: {season.get('rider_type', 'Not set')}
- Event focus: {', '.join(season.get('event_focus', [])) or 'Not set'}
- Available training time: {season.get('training_time_hours', '?')} hrs/week, {season.get('rides_per_week', '?')} rides/week
- Limitations/injuries: {season.get('limitations', 'None reported')}
- Training preferences: {season.get('training_preferences', 'Not set')}

Current season context:
- Season phase: {season.get('season_phase', 'Not set')}
- Weekly mileage goal: {season.get('weekly_mileage_goal', 'Not set')} miles
- Target events: {', '.join(season.get('target_events', [])) or 'None set'}
- Notes: {season.get('notes', 'None')}
{benchmark_text}{group_text}
Live training data:
- FTP: {context.get('ftp', 'Unknown')}W
- CTL (fitness): {context.get('ctl', 'Unknown')}
- ATL (fatigue): {context.get('atl', 'Unknown')}
- TSB (form): {context.get('tsb', 'Unknown')}
- Resting HR: {context.get('resting_hr', 'Unknown')} bpm
- HRV: {context.get('hrv', 'Unknown')}
- Sleep score: {context.get('sleep_score', 'Unknown')}
- Miles this week: {context.get('week_miles', 'Unknown')}

Recent rides:
{context.get('recent_rides_text', 'None')}

Benchmark ride history (speed trends):
{context.get('benchmark_text', 'No data yet')}

Tomorrow's weather:
{context.get('weather_text', 'Not available')}

Upcoming events (intervals.icu):
{context.get('events_text', 'None scheduled')}

Upcoming Strava club events:
{context.get('strava_events_text', 'None found')}

Be concise, actionable, and encouraging. Keep daily briefings to 3-5 sentences. For chat, be conversational but focused on training. When benchmark rides are mentioned, reference speed trends to show fitness progression."""


async def _get_live_context():
    try:
        metrics = await get_fitness_metrics()
    except Exception:
        metrics = {}
    try:
        rides = await get_recent_rides(limit=5)
        rides_text = "\n".join(f"- {r['date']}: {r['name']} ({r['miles']}mi, {int(r['elevation_ft'])}ft, {r['avg_speed_mph']}mph avg)" for r in rides) if rides else "None"
    except Exception:
        rides_text = "Error loading"
    try:
        weather = await get_tomorrow_weather()
        if weather:
            weather_text = f"{weather['date']}: High {weather['temp_max_f']}F, precip {weather['precip_in']}in, wind {weather['wind_max_mph']}mph"
        else:
            weather_text = "Not available"
    except Exception:
        weather_text = "Error loading"
    try:
        events = await get_events()
        events_text = "\n".join(f"- {e.get('start_date_local', '?')}: {e.get('name', '?')}" for e in events[:5]) if events else "None"
    except Exception:
        events_text = "Error loading"
    try:
        week_miles = await get_weekly_miles()
    except Exception:
        week_miles = "Unknown"
    try:
        season = get_season_data()
        benchmarks = season.get("benchmark_rides", [])
        if benchmarks:
            bench_history = await get_benchmark_history(benchmarks, days_back=180)
            if bench_history:
                lines = []
                for name, matches in bench_history.items():
                    lines.append(f"{name}:")
                    for m in matches[:6]:
                        lines.append(f"  {m['date']}: {m['miles']}mi @ {m['avg_speed_mph']}mph avg")
                    if len(matches) > 1:
                        speeds = [m['avg_speed_mph'] for m in matches]
                        trend = "UP" if speeds[0] > speeds[-1] else "DOWN" if speeds[0] < speeds[-1] else "FLAT"
                        lines.append(f"  Trend: {trend} ({speeds[-1]} -> {speeds[0]} mph)")
                benchmark_text = "\n".join(lines)
            else:
                benchmark_text = "No matching rides found yet"
        else:
            benchmark_text = "No benchmark rides configured"
    except Exception:
        benchmark_text = "Error loading"
    try:
        strava_events = await get_upcoming_events_from_strava()
        strava_events_text = "\n".join(f"- {e['date']}: {e['name']} ({e['club']})" for e in strava_events[:5]) if strava_events else "None found"
    except Exception:
        strava_events_text = "Error loading"

    return {
        **metrics,
        "week_miles": week_miles,
        "recent_rides_text": rides_text,
        "weather_text": weather_text,
        "events_text": events_text,
        "benchmark_text": benchmark_text,
        "strava_events_text": strava_events_text,
    }


async def generate_briefing():
    context = await _get_live_context()
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    today = datetime.now(tz).strftime("%A, %B %d")

    client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=500,
        system=_build_system_prompt(context),
        messages=[{
            "role": "user",
            "content": f"Generate today's daily briefing for {today}. Cover: any rides today, tomorrow's plan and weather, and one actionable training tip. Keep it to 3-5 sentences."
        }],
    )
    return response.content[0].text


async def chat_with_coach(user_message):
    add_chat_message("user", user_message)
    context = await _get_live_context()
    history = get_chat_history()

    messages = []
    for msg in history[:-1]:
        messages.append({"role": msg["role"], "content": msg["content"]})

    client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system=_build_system_prompt(context),
        tools=[CALENDAR_TOOL],
        messages=messages + [{"role": "user", "content": user_message}],
    )

    assistant_text = ""
    for block in response.content:
        if block.type == "text":
            assistant_text += block.text
        elif block.type == "tool_use":
            if block.name == "add_to_calendar":
                from integrations.intervals import add_calendar_event
                try:
                    result = await add_calendar_event(
                        name=block.input["name"],
                        start_date_local=block.input["start_date_local"],
                        event_type=block.input.get("type", "Ride"),
                    )
                    assistant_text += f"\n\nAdded to calendar: {result.get('name', block.input['name'])} on {block.input['start_date_local']}"
                except Exception as e:
                    assistant_text += f"\n\nFailed to add to calendar: {str(e)}"

    add_chat_message("assistant", assistant_text)
    return assistant_text
