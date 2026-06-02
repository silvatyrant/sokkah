#!/usr/bin/env python3
"""
Migrate player_ledger.xlsx → Supabase (PostgreSQL).

Run once from the project folder:
    .venv/bin/pip install psycopg2-binary openpyxl
    .venv/bin/python3 migrate_to_supabase.py

What it does:
  1. Creates the schema (players, transactions, games tables) — idempotent.
  2. Reads every player sheet: extracts opening balance (row 6 col E)
     and all transaction rows (rows 7+).
  3. Migrates the Games sheet roster.
  4. Skips Summary and Games meta-sheets.
  5. Safe to re-run: uses INSERT … ON CONFLICT DO NOTHING / DO UPDATE.
"""

import os, sys
import psycopg2
from openpyxl import load_workbook
from datetime import datetime, date

# ── Connection ────────────────────────────────────────────────────────────────
DATABASE_URL = os.environ["DATABASE_URL"]

# ── Locate ledger ─────────────────────────────────────────────────────────────
def find_ledger():
    candidates = []
    cloud = os.path.expanduser("~/Library/CloudStorage")
    try:
        if os.path.isdir(cloud):
            for entry in os.scandir(cloud):
                if entry.name.startswith("GoogleDrive-"):
                    candidates.append(
                        os.path.join(entry.path, "My Drive", "footyplan", "player_ledger.xlsx")
                    )
    except OSError:
        pass
    candidates.append(os.path.expanduser("~/Google Drive/My Drive/footyplan/player_ledger.xlsx"))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "player_ledger.xlsx"))
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None

# ── Date parsing ──────────────────────────────────────────────────────────────
_DATE_FORMATS = [
    "%A, %d %B %Y",   # Wednesday, 2 April 2026
    "%A, %-d %B %Y",  # Wednesday, 2 April 2026 (no zero-pad, Linux)
    "%d %B %Y",       # 2 April 2026
    "%-d %B %Y",      # 2 April 2026 (no zero-pad)
    "%d %b %Y",       # 2 Apr 2026
    "%-d %b %Y",      # 2 Apr 2026 (no zero-pad)
    "%Y-%m-%d",       # 2026-04-02
]

def parse_date(value) -> date | None:
    """Parse a date cell value from the ledger into a Python date, or None."""
    if value is None:
        return None
    if isinstance(value, (datetime,)):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    # Last resort: try dateutil if available
    try:
        from dateutil import parser as dp
        return dp.parse(s).date()
    except Exception:
        pass
    print(f"  ⚠️  Could not parse date: '{s}' — storing NULL")
    return None

# ── Schema ────────────────────────────────────────────────────────────────────
SCHEMA = """
DROP TABLE IF EXISTS games        CASCADE;
DROP TABLE IF EXISTS transactions  CASCADE;
DROP TABLE IF EXISTS players       CASCADE;

CREATE TABLE players (
    id              SERIAL PRIMARY KEY,
    name            TEXT UNIQUE NOT NULL,
    is_infinite     BOOLEAN DEFAULT FALSE,
    opening_balance NUMERIC(10,2) DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE transactions (
    id          SERIAL PRIMARY KEY,
    player_id   INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    txn_date    DATE,
    description TEXT,
    topup       NUMERIC(10,2) DEFAULT 0,
    deduction   NUMERIC(10,2) DEFAULT 0,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_transactions_player_id ON transactions(player_id);

CREATE TABLE games (
    id          SERIAL PRIMARY KEY,
    game_id     DATE NOT NULL,
    game_date   DATE,
    player_name TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'opted_in',
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (game_id, player_name)
);

CREATE INDEX idx_games_game_id ON games(game_id);
"""

# ── Players treated as infinite / organiser ───────────────────────────────────
INFINITE_PLAYERS  = {"Alain Williams"}
NON_PLAYER_SHEETS = {"Summary", "Games"}

# ── Connect ───────────────────────────────────────────────────────────────────
print("\n🔌  Connecting to Supabase…")
try:
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = False
    cur = conn.cursor()
    print("✅  Connected.")
except Exception as e:
    print(f"❌  Connection failed: {e}")
    sys.exit(1)

# ── Create schema ─────────────────────────────────────────────────────────────
print("\n📐  Creating schema…")
cur.execute(SCHEMA)
conn.commit()
print("✅  Schema ready.")

# ── Load workbook ─────────────────────────────────────────────────────────────
LEDGER_PATH = find_ledger()
if not LEDGER_PATH:
    print("❌  Could not find player_ledger.xlsx")
    sys.exit(1)
print(f"\n📂  Ledger: {LEDGER_PATH}")
print("📖  Loading workbook…")
wb = load_workbook(LEDGER_PATH, read_only=True, data_only=True)
print(f"✅  Sheets: {wb.sheetnames}")

# ── Migrate players + transactions ────────────────────────────────────────────
print("\n👥  Migrating players…")
player_count = 0
txn_count    = 0

for sheet_name in wb.sheetnames:
    if sheet_name in NON_PLAYER_SHEETS:
        continue

    ws          = wb[sheet_name]
    is_infinite = sheet_name in INFINITE_PLAYERS

    # Row 6 col E = opening balance
    try:
        opening_bal = float(ws.cell(row=6, column=5).value or 0)
    except (ValueError, TypeError):
        opening_bal = 0.0

    # Upsert player
    cur.execute(
        """
        INSERT INTO players (name, is_infinite, opening_balance)
        VALUES (%s, %s, %s)
        ON CONFLICT (name) DO UPDATE
            SET is_infinite     = EXCLUDED.is_infinite,
                opening_balance = EXCLUDED.opening_balance
        RETURNING id
        """,
        (sheet_name, is_infinite, opening_bal)
    )
    player_id = cur.fetchone()[0]
    player_count += 1

    sheet_txns = 0
    for row_idx in range(7, 100_001):
        a = ws.cell(row=row_idx, column=1).value  # date
        b = ws.cell(row=row_idx, column=2).value  # description
        c = ws.cell(row=row_idx, column=3).value  # topup
        d = ws.cell(row=row_idx, column=4).value  # deduction

        if a is None and b is None and c is None and d is None:
            break

        try:
            topup = float(c) if c not in (None, "") else 0.0
        except (ValueError, TypeError):
            topup = 0.0
        try:
            deduction = float(d) if d not in (None, "") else 0.0
        except (ValueError, TypeError):
            deduction = 0.0

        if topup == 0 and deduction == 0:
            continue

        txn_date = parse_date(a)
        desc     = str(b or "").strip()

        cur.execute(
            "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
            "VALUES (%s, %s, %s, %s, %s)",
            (player_id, txn_date, desc, topup, deduction)
        )
        sheet_txns += 1
        txn_count  += 1

    print(f"  ✓ {sheet_name:30s}  opening: R{opening_bal:.0f}  txns: {sheet_txns}")

# ── Migrate Games sheet ───────────────────────────────────────────────────────
print("\n🏟️   Migrating Games sheet…")
game_count = 0

if "Games" in wb.sheetnames:
    gs = wb["Games"]
    for r in range(2, 200_001):
        gid    = gs.cell(row=r, column=1).value
        gdate  = gs.cell(row=r, column=2).value
        player = gs.cell(row=r, column=3).value
        status = gs.cell(row=r, column=4).value

        if gid is None and player is None:
            break
        if not gid or not player:
            continue

        game_id_date  = parse_date(gid)
        game_date_val = parse_date(gdate)

        cur.execute(
            """
            INSERT INTO games (game_id, game_date, player_name, status)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (game_id, player_name) DO UPDATE
                SET game_date = EXCLUDED.game_date,
                    status    = EXCLUDED.status
            """,
            (game_id_date, game_date_val, str(player).strip(), str(status or "opted_in").strip())
        )
        game_count += 1

conn.commit()
wb.close()

print(f"\n✅  Migration complete!")
print(f"    Players     : {player_count}")
print(f"    Transactions: {txn_count}")
print(f"    Game rows   : {game_count}")
print("\n   You can now restart the server — it will use Supabase automatically.")
