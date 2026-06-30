"""Withings MCP Server — connects Claude to the Withings Health API."""

import json
import os
import time
import webbrowser
import http.server
import threading
import urllib.parse
from pathlib import Path
from typing import Any

import requests
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
CLIENT_ID = os.environ.get("WITHINGS_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("WITHINGS_CLIENT_SECRET", "")
REDIRECT_URI = "http://localhost:8765/callback"
TOKEN_FILE = Path(__file__).parent / ".withings_tokens.json"

BASE_AUTH = "https://account.withings.com/oauth2_user/authorize2"
TOKEN_URL = "https://wbsapi.withings.net/v2/oauth2"
API_BASE = "https://wbsapi.withings.net"

mcp = FastMCP("withings")

# ---------------------------------------------------------------------------
# Token management
# ---------------------------------------------------------------------------

def _load_tokens() -> dict:
    if TOKEN_FILE.exists():
        return json.loads(TOKEN_FILE.read_text())
    return {}


def _save_tokens(tokens: dict):
    TOKEN_FILE.write_text(json.dumps(tokens, indent=2))


def _refresh_access_token(tokens: dict) -> dict:
    resp = requests.post(TOKEN_URL, data={
        "action": "requesttoken",
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": tokens["refresh_token"],
    })
    data = resp.json()
    if data.get("status") != 0:
        raise RuntimeError(f"Token refresh failed: {data}")
    body = data["body"]
    tokens.update({
        "access_token": body["access_token"],
        "refresh_token": body["refresh_token"],
        "expires_at": time.time() + body["expires_in"],
    })
    _save_tokens(tokens)
    return tokens


def _get_access_token() -> str:
    tokens = _load_tokens()
    if not tokens:
        raise RuntimeError(
            "Not authenticated. Call the 'authorize' tool first to connect your Withings account."
        )
    if time.time() > tokens.get("expires_at", 0) - 60:
        tokens = _refresh_access_token(tokens)
    return tokens["access_token"]


def _api_get(path: str, params: dict) -> dict:
    token = _get_access_token()
    params["access_token"] = token
    resp = requests.get(f"{API_BASE}{path}", params=params)
    data = resp.json()
    if data.get("status") != 0:
        raise RuntimeError(f"Withings API error {data.get('status')}: {data.get('error')}")
    return data.get("body", {})


def _api_post(path: str, payload: dict) -> dict:
    token = _get_access_token()
    payload["access_token"] = token
    resp = requests.post(f"{API_BASE}{path}", data=payload)
    data = resp.json()
    if data.get("status") != 0:
        raise RuntimeError(f"Withings API error {data.get('status')}: {data.get('error')}")
    return data.get("body", {})


# ---------------------------------------------------------------------------
# OAuth tool
# ---------------------------------------------------------------------------

@mcp.tool()
def authorize() -> str:
    """Start the Withings OAuth2 flow. Opens a browser window for login."""
    if not CLIENT_ID or not CLIENT_SECRET:
        return (
            "Missing credentials. Set WITHINGS_CLIENT_ID and WITHINGS_CLIENT_SECRET "
            "environment variables, then restart the server."
        )

    auth_code_holder: list[str] = []
    server_done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            code = params.get("code", [None])[0]
            if code:
                auth_code_holder.append(code)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"<h1>Withings connected! You can close this tab.</h1>")
            else:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"<h1>Error: no code received.</h1>")
            server_done.set()

        def log_message(self, *args):
            pass

    httpd = http.server.HTTPServer(("localhost", 8765), Handler)
    t = threading.Thread(target=httpd.handle_request, daemon=True)
    t.start()

    url = (
        f"{BASE_AUTH}?response_type=code"
        f"&client_id={CLIENT_ID}"
        f"&redirect_uri={urllib.parse.quote(REDIRECT_URI)}"
        f"&scope=user.info,user.metrics,user.activity,user.sleepevents"
        f"&state=mcp"
    )
    webbrowser.open(url)

    server_done.wait(timeout=120)
    if not auth_code_holder:
        return "Timeout: no authorization code received within 2 minutes."

    code = auth_code_holder[0]
    resp = requests.post(TOKEN_URL, data={
        "action": "requesttoken",
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": code,
        "redirect_uri": REDIRECT_URI,
    })
    data = resp.json()
    if data.get("status") != 0:
        return f"Token exchange failed: {data}"

    body = data["body"]
    _save_tokens({
        "access_token": body["access_token"],
        "refresh_token": body["refresh_token"],
        "expires_at": time.time() + body["expires_in"],
        "userid": body.get("userid"),
    })
    return f"Successfully connected to Withings! User ID: {body.get('userid')}"


# ---------------------------------------------------------------------------
# Measurement tools
# ---------------------------------------------------------------------------

MEASTYPES = {
    1: "weight_kg",
    5: "fat_free_mass_kg",
    6: "fat_ratio_pct",
    8: "fat_mass_weight_kg",
    9: "diastolic_bp_mmhg",
    10: "systolic_bp_mmhg",
    11: "heart_pulse_bpm",
    54: "spo2_pct",
    71: "body_temperature_c",
    76: "muscle_mass_kg",
    88: "bone_mass_kg",
    91: "pulse_wave_velocity",
}


def _parse_measurements(groups: list) -> list[dict]:
    results = []
    for g in groups:
        date = g.get("date")
        row: dict[str, Any] = {"timestamp": date}
        for m in g.get("measures", []):
            key = MEASTYPES.get(m["type"])
            if key:
                value = m["value"] * (10 ** m["unit"])
                row[key] = round(value, 3)
        if len(row) > 1:
            results.append(row)
    return results


@mcp.tool()
def get_measurements(
    start_date: str = "",
    end_date: str = "",
    meastype: int = 0,
) -> str:
    """
    Get body measurements (weight, fat %, blood pressure, heart rate, SpO2, etc.).

    Args:
        start_date: YYYY-MM-DD (optional)
        end_date: YYYY-MM-DD (optional)
        meastype: Withings measure type int (0 = all). Common: 1=weight, 6=fat%, 9=diastolic BP, 10=systolic BP, 11=heart rate
    """
    params: dict = {"action": "getmeas", "meastypes": meastype or ""}
    if start_date:
        import datetime
        params["startdate"] = int(datetime.datetime.strptime(start_date, "%Y-%m-%d").timestamp())
    if end_date:
        import datetime
        params["enddate"] = int(datetime.datetime.strptime(end_date, "%Y-%m-%d").timestamp()) + 86399
    body = _api_get("/measure", params)
    groups = body.get("measuregrps", [])
    parsed = _parse_measurements(groups)
    return json.dumps(parsed, indent=2)


@mcp.tool()
def get_weight_history(start_date: str = "", end_date: str = "") -> str:
    """
    Get weight and body composition history (weight, fat %, muscle, bone mass).

    Args:
        start_date: YYYY-MM-DD (optional)
        end_date: YYYY-MM-DD (optional)
    """
    return get_measurements(start_date=start_date, end_date=end_date, meastype=0)


@mcp.tool()
def get_blood_pressure(start_date: str = "", end_date: str = "") -> str:
    """
    Get blood pressure and heart pulse measurements.

    Args:
        start_date: YYYY-MM-DD (optional)
        end_date: YYYY-MM-DD (optional)
    """
    return get_measurements(start_date=start_date, end_date=end_date, meastype=9)


# ---------------------------------------------------------------------------
# Sleep tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_sleep_summary(start_date: str, end_date: str) -> str:
    """
    Get sleep summary data (duration, sleep stages, wake-ups, HRV, snoring).

    Args:
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
    """
    import datetime
    body = _api_get("/v2/sleep", {
        "action": "getsummary",
        "startdateymd": start_date,
        "enddateymd": end_date,
        "data_fields": (
            "nb_rem_episodes,sleep_efficiency,sleep_latency,"
            "total_sleep_time,total_timeinbed,wakeup_count,"
            "wakeupcount,durationtosleep,remsleepduration,"
            "lightsleepduration,deepsleepduration,hr_average,"
            "hr_min,hr_max,rr_average,rr_min,rr_max,snoring,"
            "snoringepisodecount,out_of_bed_count,sleep_score"
        ),
    })
    return json.dumps(body.get("series", []), indent=2)


@mcp.tool()
def get_sleep_detail(start_date: str, end_date: str) -> str:
    """
    Get detailed sleep stage timeline (AWAKE, LIGHT, DEEP, REM per interval).

    Args:
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
    """
    import datetime
    start_ts = int(datetime.datetime.strptime(start_date, "%Y-%m-%d").timestamp())
    end_ts = int(datetime.datetime.strptime(end_date, "%Y-%m-%d").timestamp()) + 86399
    body = _api_get("/v2/sleep", {
        "action": "get",
        "startdate": start_ts,
        "enddate": end_ts,
        "data_fields": "hr,rr,snoring",
    })
    return json.dumps(body, indent=2)


# ---------------------------------------------------------------------------
# Activity tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_activity_summary(start_date: str, end_date: str) -> str:
    """
    Get daily activity summary (steps, distance, calories, active time, elevation).

    Args:
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
    """
    body = _api_get("/v2/measure", {
        "action": "getactivity",
        "startdateymd": start_date,
        "enddateymd": end_date,
        "data_fields": (
            "steps,distance,elevation,soft,moderate,intense,"
            "active,calories,totalcalories,hr_average,hr_min,"
            "hr_max,hr_zone_0,hr_zone_1,hr_zone_2,hr_zone_3"
        ),
    })
    return json.dumps(body.get("activities", []), indent=2)


@mcp.tool()
def get_workouts(start_date: str, end_date: str) -> str:
    """
    Get workout sessions tracked by Withings (type, duration, calories, HR).

    Args:
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
    """
    import datetime
    start_ts = int(datetime.datetime.strptime(start_date, "%Y-%m-%d").timestamp())
    end_ts = int(datetime.datetime.strptime(end_date, "%Y-%m-%d").timestamp()) + 86399
    body = _api_get("/v2/measure", {
        "action": "getworkouts",
        "startdate": start_ts,
        "enddate": end_ts,
        "data_fields": (
            "calories,intensity,manual_distance,manual_calories,"
            "hr_average,hr_min,hr_max,hr_zone_0,hr_zone_1,"
            "hr_zone_2,hr_zone_3,pause_duration,algo_pause_duration,"
            "spo2_average,steps,distance,elevation,pool_laps,"
            "pool_length,repetitions"
        ),
    })
    return json.dumps(body.get("series", []), indent=2)


# ---------------------------------------------------------------------------
# User info
# ---------------------------------------------------------------------------

@mcp.tool()
def get_user_info() -> str:
    """Get basic Withings user profile information."""
    body = _api_get("/v2/user", {"action": "getdevice"})
    return json.dumps(body, indent=2)


@mcp.tool()
def get_devices() -> str:
    """List all Withings devices connected to the account."""
    body = _api_get("/v2/user", {"action": "getdevice"})
    return json.dumps(body.get("devices", []), indent=2)


# ---------------------------------------------------------------------------
# Heart rate
# ---------------------------------------------------------------------------

@mcp.tool()
def get_heart_rate(start_date: str, end_date: str) -> str:
    """
    Get heart rate measurements from Withings devices.

    Args:
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
    """
    return get_measurements(start_date=start_date, end_date=end_date, meastype=11)


# ---------------------------------------------------------------------------
# Intraday activity (high-resolution)
# ---------------------------------------------------------------------------

@mcp.tool()
def get_intraday_activity(date: str) -> str:
    """
    Get intraday (minute-by-minute) steps, calories, and heart rate for a day.

    Args:
        date: YYYY-MM-DD
    """
    import datetime
    start_ts = int(datetime.datetime.strptime(date, "%Y-%m-%d").timestamp())
    end_ts = start_ts + 86399
    body = _api_get("/v2/measure", {
        "action": "getintradayactivity",
        "startdate": start_ts,
        "enddate": end_ts,
        "data_fields": "steps,calories,elevation,stroke,pool_lap,distance,spo2_auto,heart_rate",
    })
    return json.dumps(body.get("series", {}), indent=2)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
