#!/usr/bin/env python3
"""
LEGACY: only updates the old Excel ledger, not the app's database.
To add a player to the app, use Add Player on the Players tab.

Add a new player to the ledger by cloning an existing player sheet.
Usage:  .venv/bin/python3 add_player.py "Player Name" <opening_balance>
"""

import sys, os, copy
from datetime import date
from openpyxl import load_workbook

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

# ── Args ──────────────────────────────────────────────────────────────────────
if len(sys.argv) < 2:
    print("Usage: .venv/bin/python3 add_player.py \"Player Name\" [opening_balance]")
    sys.exit(1)

NAME    = sys.argv[1].strip()
OPENING = float(sys.argv[2]) if len(sys.argv) > 2 else 0
TODAY   = date.today().strftime("%-d %b %Y")

ledger = find_ledger()
if not ledger:
    print("❌  Could not find player_ledger.xlsx.")
    sys.exit(1)
print(f"📂  Ledger: {ledger}")

wb = load_workbook(ledger)

if NAME in wb.sheetnames:
    print(f"⚠️   '{NAME}' already exists — nothing changed.")
    sys.exit(0)

# ── Clone a clean template sheet ─────────────────────────────────────────────
# Pick a player with no transactions as the template source
TEMPLATE = next(
    (s for s in wb.sheetnames if s not in ("Summary", "Games", "Alain Williams")),
    None
)
if not TEMPLATE:
    print("❌  No template sheet found.")
    sys.exit(1)

print(f"📋  Cloning from: {TEMPLATE}")
src = wb[TEMPLATE]
ws  = wb.copy_worksheet(src)
ws.title = NAME

# ── Clear all transaction rows (7 onwards) and reset opening balance ──────────
for row in ws.iter_rows(min_row=7):
    for cell in row:
        if cell.column in (1, 2, 3, 4):   # A, B, C, D — leave E formula intact
            cell.value = None

# Update opening balance row (row 6)
ws.cell(row=6, column=1).value = TODAY
ws.cell(row=6, column=2).value = "Opening Balance"
ws.cell(row=6, column=3).value = None
ws.cell(row=6, column=4).value = None
ws.cell(row=6, column=5).value = OPENING

# ── Sort into alphabetical position ──────────────────────────────────────────
NON_PLAYER = {"Summary", "Games"}
players = sorted([s for s in wb.sheetnames if s not in NON_PLAYER], key=str.lower)
target_abs = 2 + players.index(NAME)   # Summary=0, Games=1, players start at 2
current    = wb.sheetnames.index(NAME)
wb.move_sheet(NAME, offset=target_abs - current)

wb.save(ledger)
print(f"✅  Added '{NAME}' (opening balance R{OPENING:.0f})")
print(f"    Sheet {wb.sheetnames.index(NAME) + 1} of {len(wb.sheetnames)}: {wb.sheetnames[wb.sheetnames.index(NAME)]}")
