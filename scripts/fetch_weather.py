#!/usr/bin/env python3
"""Current temperature (°C) for Blessington from Open-Meteo -> edition.json weather.now (temp, condition, is_day).

Open-Meteo's free API is for NON-COMMERCIAL use only. Before selling ads, switch to a commercial
Open-Meteo plan or to Met Éireann open data (CC BY 4.0, with attribution). See README.
On failure the previous weather is kept, so the build never breaks because of the weather.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, load_json, save_json, get_json

LAT, LON = 53.17, -6.53
URL = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
       "&current=temperature_2m,weather_code,is_day"
       "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_gusts_10m_max&forecast_days=5&timezone=Europe%2FDublin")

def condition(code):
    """WMO weather code -> one of the icons build.py knows."""
    if code in (0, 1):
        return "clear", "Clear"
    if code == 2:
        return "partly_cloudy", "Partly cloudy"
    if code in (3, 45, 48):
        return "cloudy", "Cloudy" if code == 3 else "Fog"
    if 51 <= code <= 57:
        return "drizzle", "Drizzle"
    if 61 <= code <= 67 or 80 <= code <= 82 or code >= 95:
        return "rain", "Rain"
    if 71 <= code <= 77 or code in (85, 86):
        return "cloudy", "Snow"
    return "cloudy", "Cloudy"

def main():
    ed = load_json("data", "edition.json")
    try:
        d = get_json(URL.format(lat=LAT, lon=LON))
        cur = d["current"]
        cond, text = condition(int(cur["weather_code"]))
        ed["weather"]["now"] = {"temp": round(float(cur["temperature_2m"]), 1), "condition": cond,
                                "text": text, "is_day": bool(cur.get("is_day", 1))}
        daily = d.get("daily", {})
        from datetime import date
        nxt = []
        for i in range(1, min(5, len(daily.get("time", [])))):
            day = date.fromisoformat(daily["time"][i]).strftime("%a")
            nxt.append({"day": day, "high": daily["temperature_2m_max"][i], "low": daily["temperature_2m_min"][i],
                        "condition": condition(int(daily["weather_code"][i]))[0]})
        if daily.get("time"):
            ed["weather"]["today"] = {"high": daily["temperature_2m_max"][0], "low": daily["temperature_2m_min"][0],
                                      "rain_chance": (daily.get("precipitation_probability_max") or [None])[0],
                                      "gust_kmh": (daily.get("wind_gusts_10m_max") or [None])[0]}
        if nxt:
            ed["weather"]["next"] = nxt
        ed["weather"]["source"] = "Open-Meteo (non-commercial free tier)"
        save_json(ed, "data", "edition.json")
        log(f"weather: {ed['weather']['now']['temp']}°C, {text}")
    except Exception as ex:
        log(f"weather failed, keeping previous values: {type(ex).__name__}: {ex}")

if __name__ == "__main__":
    main()
