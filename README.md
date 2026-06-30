# Withings MCP Server

A [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that connects Claude to your [Withings](https://www.withings.com) health data — weight, body composition, sleep, blood pressure, activity, workouts, and more.

## Features

| Tool | Description |
|------|-------------|
| `authorize` | OAuth2 login flow (run once) |
| `get_weight_history` | Weight, fat %, muscle mass, bone mass |
| `get_blood_pressure` | Systolic/diastolic BP + heart rate |
| `get_sleep_summary` | Sleep stages, score, HRV, snoring |
| `get_sleep_detail` | Minute-by-minute sleep stage timeline |
| `get_activity_summary` | Daily steps, calories, distance, active time |
| `get_workouts` | Workout sessions with HR zones |
| `get_intraday_activity` | Minute-level steps + heart rate for a day |
| `get_heart_rate` | Heart rate measurements |
| `get_measurements` | Raw measurements by type |
| `get_devices` | Connected Withings devices |
| `get_user_info` | Account info |

## Requirements

- Python 3.10+
- A [Withings account](https://www.withings.com)
- A Withings Developer app ([developer.withings.com](https://developer.withings.com))

## Setup

### 1. Create a Withings Developer App

1. Go to [developer.withings.com/dashboard](https://developer.withings.com/dashboard)
2. Select **Europe Cloud** (or US Cloud if applicable)
3. Log in with your Withings account
4. Create a new application:
   - **Callback URL:** `http://localhost:8765/callback`
5. Copy your **Client ID** and **Client Secret**

### 2. Install

```bash
git clone https://github.com/YOUR_USERNAME/withings-mcp.git
cd withings-mcp
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):

```json
{
  "mcpServers": {
    "withings": {
      "command": "/ABSOLUTE/PATH/withings-mcp/venv/bin/python3",
      "args": ["/ABSOLUTE/PATH/withings-mcp/server.py"],
      "env": {
        "WITHINGS_CLIENT_ID": "YOUR_CLIENT_ID",
        "WITHINGS_CLIENT_SECRET": "YOUR_CLIENT_SECRET"
      }
    }
  }
}
```

**Windows path:** `C:\Users\YOU\AppData\Roaming\Claude\claude_desktop_config.json`

### 4. Authorize (once)

Restart Claude Desktop, then in a chat ask Claude to call the `authorize` tool. A browser window will open — log in with your Withings account. Done.

## Usage Examples

- *"How has my weight changed over the last month?"*
- *"Show me my sleep quality for the past week"*
- *"What was my blood pressure in June?"*
- *"Analyze my activity this week"*
- *"What's my average resting heart rate?"*

## Scopes

The server requests these Withings API scopes:
- `user.info` — profile
- `user.metrics` — measurements (weight, BP, etc.)
- `user.activity` — steps, calories, workouts
- `user.sleepevents` — sleep data

## Token Storage

OAuth tokens are stored locally in `.withings_tokens.json` next to `server.py`. They refresh automatically. This file is excluded from git via `.gitignore`.

## License

MIT
