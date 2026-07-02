import os
import json
import asyncio
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

from data.files import (
    get_briefing_cache, set_briefing_cache,
    get_chat_history, get_season_data, set_season_data,
    get_workout_library,
)
from coach import generate_briefing, chat_with_coach, _get_live_context
from integrations.intervals import get_fitness_metrics, get_events
from integrations.strava import get_recent_rides, get_weekly_miles, get_activities_for_month, get_benchmark_history
from integrations.weather import get_forecast

app = FastAPI(title="Your Coach Bot")
app.mount("/static", StaticFiles(directory=BASE_DIR / "web" / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "web" / "templates")


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    tz_name = os.environ.get("BRIEFING_TIMEZONE", "America/New_York")
    cache = get_briefing_cache(tz_name)

    if cache:
        briefing = cache["briefing"]
    else:
        try:
            briefing = await generate_briefing()
            set_briefing_cache(briefing)
        except Exception as e:
            briefing = f"Briefing unavailable: {e}"

    try:
        metrics = await get_fitness_metrics()
    except Exception:
        metrics = {}
    try:
        week_miles = await get_weekly_miles()
    except Exception:
        week_miles = 0
    try:
        rides = await get_recent_rides(limit=10)
    except Exception:
        rides = []

    season = get_season_data()
    goal = season.get("weekly_mileage_goal", 0) or 1
    pct = min(100, round((week_miles / goal) * 100)) if goal else 0

    try:
        benchmarks = season.get("benchmark_rides", [])
        benchmark_trends = await get_benchmark_history(benchmarks, days_back=180) if benchmarks else {}
    except Exception:
        benchmark_trends = {}

    return templates.TemplateResponse("index.html", {
        "request": request,
        "briefing": briefing,
        "metrics": metrics,
        "week_miles": week_miles,
        "weekly_goal": season.get("weekly_mileage_goal", 0),
        "weekly_pct": pct,
        "rides": rides,
        "chat_history": get_chat_history(),
        "benchmark_trends": benchmark_trends,
    })


@app.post("/refresh-briefing")
async def refresh_briefing(request: Request):
    try:
        briefing = await generate_briefing()
        set_briefing_cache(briefing)
    except Exception as e:
        briefing = f"Error: {e}"
    return RedirectResponse("/", status_code=303)


@app.post("/chat")
async def chat(request: Request):
    form = await request.form()
    message = form.get("message", "").strip()
    if message:
        await chat_with_coach(message)
        asyncio.create_task(_silent_refresh_briefing())
    return RedirectResponse("/", status_code=303)


async def _silent_refresh_briefing():
    try:
        briefing = await generate_briefing()
        set_briefing_cache(briefing)
    except Exception:
        pass


@app.get("/calendar", response_class=HTMLResponse)
async def calendar(request: Request, year: int = None, month: int = None):
    tz = ZoneInfo(os.environ.get("BRIEFING_TIMEZONE", "America/New_York"))
    now = datetime.now(tz)
    if year is None:
        year = now.year
    if month is None:
        month = now.month

    try:
        activities_by_day = await get_activities_for_month(year, month)
    except Exception:
        activities_by_day = {}

    try:
        events = await get_events(
            oldest=f"{year}-{month:02d}-01",
            newest=f"{year}-{month:02d}-28",
        )
    except Exception:
        events = []

    events_by_day = {}
    for e in events:
        d = e.get("start_date_local", "")[:10]
        if d:
            day = int(d.split("-")[2])
            if day not in events_by_day:
                events_by_day[day] = []
            events_by_day[day].append(e)

    import calendar as cal
    month_name = cal.month_name[month]
    first_weekday, num_days = cal.monthrange(year, month)
    weeks = []
    current_week = [None] * first_weekday
    for day in range(1, num_days + 1):
        current_week.append(day)
        if len(current_week) == 7:
            weeks.append(current_week)
            current_week = []
    if current_week:
        current_week.extend([None] * (7 - len(current_week)))
        weeks.append(current_week)

    prev_month = month - 1
    prev_year = year
    if prev_month < 1:
        prev_month = 12
        prev_year -= 1
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    return templates.TemplateResponse("calendar.html", {
        "request": request,
        "year": year,
        "month": month,
        "month_name": month_name,
        "weeks": weeks,
        "activities_by_day": activities_by_day,
        "events_by_day": events_by_day,
        "prev_year": prev_year,
        "prev_month": prev_month,
        "next_year": next_year,
        "next_month": next_month,
    })


@app.get("/power", response_class=HTMLResponse)
async def power(request: Request):
    from integrations.intervals import get_power_curves, get_athlete_profile, extract_ftp

    try:
        profile = await get_athlete_profile()
        ftp = extract_ftp(profile)
    except Exception:
        ftp = None

    try:
        pc_data = await get_power_curves()
        curves_list = pc_data.get("list", [])
        if curves_list:
            curve = curves_list[0]
            secs = curve.get("secs", [])
            values = curve.get("values", [])
        else:
            secs, values = [], []
    except Exception:
        secs, values = [], []

    def _get_best(target_secs):
        if not secs:
            return None
        best = None
        best_diff = float("inf")
        for i, s in enumerate(secs):
            diff = abs(s - target_secs)
            if diff < best_diff:
                best_diff = diff
                best = values[i] if i < len(values) else None
        return best

    peak_5s = _get_best(5)
    peak_1min = _get_best(60)
    peak_5min = _get_best(300)
    peak_20min = _get_best(1200)

    curve_data = []
    for i, s in enumerate(secs):
        if i < len(values) and values[i] and s >= 5:
            curve_data.append({"x": s, "y": values[i]})

    efforts = []
    labels = [
        ("5 sec", 5), ("1 min", 60), ("5 min", 300),
        ("10 min", 600), ("20 min", 1200), ("1 hour", 3600),
    ]
    for label, target in labels:
        val = _get_best(target)
        if val:
            pct_ftp = round((val / ftp) * 100) if ftp else None
            efforts.append({"label": label, "watts": val, "pct_ftp": pct_ftp})

    return templates.TemplateResponse("power.html", {
        "request": request,
        "ftp": ftp,
        "w_per_kg": round(ftp / 80, 1) if ftp else None,
        "peak_5s": peak_5s,
        "peak_1min": peak_1min,
        "peak_5min": peak_5min,
        "peak_20min": peak_20min,
        "curve_data": json.dumps(curve_data),
        "efforts": efforts,
    })


@app.get("/library", response_class=HTMLResponse)
async def library(request: Request):
    workouts = get_workout_library()
    return templates.TemplateResponse("library.html", {
        "request": request,
        "workouts": workouts,
    })


@app.get("/newseason", response_class=HTMLResponse)
async def newseason_form(request: Request):
    season = get_season_data()
    return templates.TemplateResponse("newseason.html", {
        "request": request,
        "season": season,
        "saved": False,
    })


@app.post("/newseason", response_class=HTMLResponse)
async def newseason_save(request: Request):
    form = await request.form()
    data = {
        "weekly_mileage_goal": int(form.get("weekly_mileage_goal", 0) or 0),
        "training_time_hours": float(form.get("training_time_hours", 0) or 0),
        "rides_per_week": int(form.get("rides_per_week", 0) or 0),
        "season_phase": form.get("season_phase", ""),
        "rider_type": form.get("rider_type", ""),
        "event_focus": [e.strip() for e in form.get("event_focus", "").split("\n") if e.strip()],
        "target_events": [e.strip() for e in form.get("target_events", "").split("\n") if e.strip()],
        "limitations": form.get("limitations", ""),
        "training_preferences": form.get("training_preferences", ""),
        "notes": form.get("notes", ""),
        "benchmark_rides": json.loads(form.get("benchmark_rides_json", "[]") or "[]"),
        "regular_group_rides": json.loads(form.get("group_rides_json", "[]") or "[]"),
    }
    set_season_data(data)
    season = get_season_data()
    return templates.TemplateResponse("newseason.html", {
        "request": request,
        "season": season,
        "saved": True,
    })


@app.get("/api/briefing")
async def api_briefing():
    try:
        briefing = await generate_briefing()
        set_briefing_cache(briefing)
        return {"briefing": briefing, "status": "ok"}
    except Exception as e:
        return {"briefing": str(e), "status": "error"}
