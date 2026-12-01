# SANLAM FIVES – Game Manager

A local web app for managing a weekly Wednesday 5-a-side football group. Handles player balances, game rosters, top-ups, credit transfers, and WhatsApp team sheet generation. Backed by Supabase (PostgreSQL).

---

## Features

The app has three tabs:

- **Games** – game date, roster, balance deductions and duties, plus the Team Sheet and Balances messages
- **Finances** – top-ups, credit transfers and refunds
- **Players** – add players and see everyone's balance

- **Player balances** – track credits, top-ups, and game deductions per player
- **Add players** – create a player with an optional opening balance on the Players tab
- **Game roster** – opt players in, mark payment method (balance or cash), save the roster
- **Team sheet generator** – produces a formatted WhatsApp message with the squad, unpaid list, bibs duty, and gate code
- **Top-up recording** – log EFT or cash payments directly from the UI
- **Credit transfer** – record one player paying on behalf of another
- **Historical games** – select any past game date to restore and view its roster
- **Supabase backend** – all data stored in PostgreSQL; no dependency on the local Excel file at runtime

---

## Stack

| Layer | Technology |
|---|---|
| Frontend | Single-file HTML/JS (`team_sheet_generator.html`) |
| Backend | Python / Flask (`server.py`) |
| Database | Supabase (PostgreSQL via connection pooler) |
| Legacy data | `player_ledger.xlsx` (migrated; kept as backup) |

---

## Setup

### 1. Prerequisites

- Python 3.11+
- A Supabase project (free tier works)

### 2. Create the virtual environment

```bash
cd "Manage soccer games"
python3 -m venv .venv
.venv/bin/pip install flask psycopg2-binary openpyxl
```

### 3. Configure the database connection

Edit the `DATABASE_URL` constant near the top of both `server.py` and `migrate_to_supabase.py`:

```python
DATABASE_URL = "postgresql://postgres.<project-ref>:<password>@aws-1-eu-central-1.pooler.supabase.com:5432/postgres"
```

> **Note:** Supabase free-tier projects require the **connection pooler** URL (not the direct `db.*` hostname) for IPv4 compatibility. URL-encode any special characters in the password (e.g. `$` → `%24`).

### 4. Migrate from Excel (first run only)

```bash
.venv/bin/python3 migrate_to_supabase.py
```

This drops and recreates the schema, then imports all players, transaction history, and game rosters from `player_ledger.xlsx`. Safe to re-run — it always starts from a clean slate.

### 5. Start the server

```bash
.venv/bin/python3 server.py
```

Or double-click **Start SANLAM FIVES.command**.

Open [http://localhost:5555](http://localhost:5555) in your browser.

---

## Database schema

### `players`
| Column | Type | Description |
|---|---|---|
| `id` | serial PK | |
| `name` | text unique | Player display name |
| `is_infinite` | boolean | True for organisers (no deductions) |
| `opening_balance` | numeric | Balance carried over from Excel migration |

### `transactions`
| Column | Type | Description |
|---|---|---|
| `id` | serial PK | |
| `player_id` | integer FK | References `players.id` |
| `txn_date` | date | Date of transaction |
| `description` | text | e.g. `"EFT"`, `"Game – Wednesday, 4 June 2026"` |
| `topup` | numeric | Amount credited (0 if deduction) |
| `deduction` | numeric | Amount debited (0 if top-up) |

**Balance formula:** `opening_balance + SUM(topup) - SUM(deduction)`

### `games`
| Column | Type | Description |
|---|---|---|
| `id` | serial PK | |
| `game_id` | date unique per player | ISO date identifying the game |
| `game_date` | date | Same date (kept for display) |
| `player_name` | text | Player name |
| `status` | text | `paid_balance`, `paid_cash`, `opted_in`, or `organiser` |

---

## Utility scripts

### `add_player.py`
**Legacy:** only updates the old Excel ledger, so players added this way won't appear in the app. Use **Add Player** on the app's **Players** tab instead.

```bash
.venv/bin/python3 add_player.py "Player Name" <opening_balance>
```

### `fix_game_date.py`
Fix a game that was recorded against the wrong date in the Excel ledger. Configure `WRONG_GAME_ID` / `CORRECT_GAME_ID` at the top of the file before running.

```bash
.venv/bin/python3 fix_game_date.py
```

---

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/players` | All players with current balances |
| `POST` | `/api/players` | Create a player (`name`, optional `opening_balance`) |
| `GET` | `/api/game?game_id=YYYY-MM-DD` | Roster for a specific game |
| `POST` | `/api/save-game` | Save roster and process deductions |
| `POST` | `/api/topup` | Record a top-up for a player |
| `POST` | `/api/transfer` | Transfer credit between two players |
| `GET` | `/api/status` | Health check (DB connectivity) |
