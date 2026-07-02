import os
import httpx


async def get_forecast():
    lat = os.environ.get("WEATHER_LAT", "40.7128")
    lon = os.environ.get("WEATHER_LON", "-74.0060")
    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        f"&daily=temperature_2m_max,precipitation_sum,wind_speed_10m_max"
        f"&forecast_days=2"
        f"&wind_speed_unit=mph"
        f"&temperature_unit=fahrenheit"
        f"&precipitation_unit=inch"
    )
    async with httpx.AsyncClient() as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()

    daily = data.get("daily", {})
    dates = daily.get("time", [])
    temps = daily.get("temperature_2m_max", [])
    precip = daily.get("precipitation_sum", [])
    wind = daily.get("wind_speed_10m_max", [])

    forecast = []
    for i, date in enumerate(dates):
        forecast.append({
            "date": date,
            "temp_max_f": temps[i] if i < len(temps) else None,
            "precip_in": precip[i] if i < len(precip) else None,
            "wind_max_mph": wind[i] if i < len(wind) else None,
        })
    return forecast


async def get_tomorrow_weather():
    forecast = await get_forecast()
    if len(forecast) >= 2:
        return forecast[1]
    if len(forecast) == 1:
        return forecast[0]
    return None
