# Telegram Key Bot (MIGUL PRO)

A Telegram bot with admin and reseller role system for license key management, with a FastAPI authentication endpoint for C# clients.

## Features

- **Admin Panel** — create free keys, reset HWID, ban keys, manage resellers (add/remove, balance top-up/deduction), manage admins, view all keys and stats
- **Reseller Panel** — generate keys by spending credits, ban keys, reset HWID, check key status, view own keys
- **/hwid command** — reset HWID (admin: any key | reseller: own keys only)
- **/bankey command** — ban a key (admin: any key | reseller: own keys only)
- **FastAPI /auth endpoint** — C# client authentication via POST request
- **Key formats** — 16-char uppercase alphanumeric (e.g. `IRDTAG6OWVP29P9E`)

## Credit Costs

| Duration | Credits |
|----------|---------|
| 1 day    | 2 cr    |
| 7 days   | 5 cr    |
| 31 days  | 8 cr    |
| Lifetime | 20 cr   |

## Setup

### Environment Variables

| Variable    | Description                                          |
|-------------|------------------------------------------------------|
| `BOT_TOKEN` | Telegram bot token from @BotFather                  |
| `OWNER_IDS` | Comma-separated Telegram user IDs for permanent admins |

### Deploy on Railway

1. Upload this folder to a GitHub repo
2. Create a new Railway project and connect the repo
3. Set environment variables: `BOT_TOKEN` and `OWNER_IDS`
4. Railway will auto-detect and run `python main.py`

### Run Locally

```bash
pip install -r requirements.txt
BOT_TOKEN=your_token OWNER_IDS=123456789 python main.py
```

## API Endpoint

```
POST /auth
Content-Type: application/json

{
  "key": "IRDTAG6OWVP29P9E",
  "hwid": "HARDWARE-ID-STRING"
}
```

## File Structure

```
main.py          # Bot logic + FastAPI server
database.py      # SQLite database layer
requirements.txt # Python dependencies
Procfile         # Railway/Heroku process config
railway.json     # Railway deployment config
README.md        # This file
```
