#!/usr/bin/env python3
"""
Fix a game date recorded against the wrong week.
Renames all ledger deduction rows and Games sheet entries from WRONG_DATE → CORRECT_DATE.

Usage: .venv/bin/python3 fix_game_date.py
"""

import os
from openpyxl import load_workbook

# ── Configure these two dates ─────────────────────────────────────────────────
WRONG_GAME_ID   = "2026-06-03"               # game_id stored in Games sheet (ISO)
WRONG_DATE_STR  = "Wednesday, 3 June 2026"   # as written in player ledger rows

CORRECT_GAME_ID  = "2026-05-27"              # what it should be
CORRECT_DATE_STR = "Wednesday, 27 May 2026"  # what it should be
# ─────────────────────────────────────────────────────────────────────────────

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

ledger = find_ledger()
if not ledger:
    print("❌  Could not find player_ledger.xlsx.")
    raise SystemExit(1)
print(f"📂  Ledger: {ledger}\n")

wb = load_workbook(ledger)
NON_PLAYER = {"Summary", "Games"}
changes = []

# ── 1. Fix player ledger sheets ───────────────────────────────────────────────
print("=== Player sheets ===")
for name in wb.sheetnames:
    if name in NON_PLAYER:
        continue
    ws = wb[name]
    for r in range(7, 10001):
        a = ws.cell(r, 1).value
        b = ws.cell(r, 2).value
        if a is None and b is None:
            break
        a_str = str(a or "")
        b_str = str(b or "")
        if WRONG_DATE_STR in a_str or WRONG_DATE_STR in b_str:
            print(f"  {name:25s}  row {r}: '{a_str}' → fixing")
            if WRONG_DATE_STR in a_str:
                ws.cell(r, 1).value = a_str.replace(WRONG_DATE_STR, CORRECT_DATE_STR)
            if WRONG_DATE_STR in b_str:
                ws.cell(r, 2).value = b_str.replace(WRONG_DATE_STR, CORRECT_DATE_STR)
            changes.append(f"{name} row {r}")

# ── 2. Fix Games sheet ────────────────────────────────────────────────────────
print("\n=== Games sheet ===")
gs = wb["Games"]
for r in range(2, 100001):
    gid = gs.cell(r, 1).value
    dt  = gs.cell(r, 2).value
    if gid is None and dt is None:
        break
    if str(gid or "") == WRONG_GAME_ID:
        player = gs.cell(r, 3).value
        print(f"  row {r}: {player}")
        gs.cell(r, 1).value = CORRECT_GAME_ID
        gs.cell(r, 2).value = CORRECT_DATE_STR
        changes.append(f"Games row {r} ({player})")

if not changes:
    print(f"\n⚠️  No entries found for '{WRONG_DATE_STR}' — nothing changed.")
    print("Check WRONG_DATE_STR / WRONG_GAME_ID at the top of this script.")
else:
    wb.save(ledger)
    print(f"\n✅  Fixed {len(changes)} entries: {WRONG_GAME_ID} → {CORRECT_GAME_ID}")
