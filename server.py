#!/usr/bin/env python3
"""SANLAM FIVES – local server backed by Supabase (PostgreSQL)."""

from flask import Flask, jsonify, request, send_from_directory
from datetime import date, datetime
import math, os, psycopg2, psycopg2.extras

app = Flask(__name__)

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ["DATABASE_URL"]
GAME_COST    = 35

MAX_NAME_LENGTH     = 80
MAX_OPENING_BALANCE = 100_000

# Players whose balance is treated as infinite on the frontend (organisers).
# Excluded from ledger deductions and the balances message.
INFINITE_BALANCE_PLAYERS = {"Alain Williams"}


# ── DB connection ─────────────────────────────────────────────────────────────

def get_db():
    """Return a fresh psycopg2 connection with RealDictCursor."""
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = False
    return conn


# ── Helpers ───────────────────────────────────────────────────────────────────

def _calc_balance(cur, player_id: int, opening: float) -> float:
    cur.execute(
        "SELECT COALESCE(SUM(topup),0) - COALESCE(SUM(deduction),0) AS net "
        "FROM transactions WHERE player_id = %s",
        (player_id,)
    )
    net = float(cur.fetchone()["net"])
    return round(opening + net, 2)


def _get_player(cur, name: str) -> dict | None:
    cur.execute(
        "SELECT id, name, is_infinite, opening_balance FROM players WHERE name = %s",
        (name,)
    )
    return cur.fetchone()


def _parse_date(value: str) -> date | None:
    """
    Parse a date string from the frontend into a Python date.
    Accepts ISO (2026-04-02) — the standard HTML date-input format.
    Falls back gracefully for any other format psycopg2 can handle.
    """
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        pass
    # Fallback: let psycopg2 try to cast it natively
    return value.strip() or None


def _iso_to_formatted(iso_date: str) -> str:
    """Convert ISO date string (2026-04-02) → 'Wednesday, 2 April 2026' (for display only)."""
    try:
        dt     = datetime.strptime(iso_date, "%Y-%m-%d")
        days   = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
        months = ["January","February","March","April","May","June",
                  "July","August","September","October","November","December"]
        return f"{days[dt.weekday()]}, {dt.day} {months[dt.month - 1]} {dt.year}"
    except Exception:
        return iso_date


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "team_sheet_generator.html")


@app.route("/api/players")
def get_players():
    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT id, name, is_infinite, opening_balance FROM players ORDER BY name")
        rows    = cur.fetchall()
        players = []
        for r in rows:
            bal = _calc_balance(cur, r["id"], float(r["opening_balance"]))
            players.append({
                "name":     r["name"],
                "balance":  bal,
                "infinite": r["is_infinite"],
                "can_pay":  r["is_infinite"] or bal >= GAME_COST,
            })
        cur.close(); conn.close()
        return jsonify({"players": players, "game_cost": GAME_COST})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/players", methods=["POST"])
def add_player():
    """
    Create a new player.
    Payload: { name: "Player Name", opening_balance?: 0 }
    Names are unique regardless of case or extra spaces.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return jsonify({"error": "Player name is required"}), 400

    name = " ".join(data["name"].split())
    if not name:
        return jsonify({"error": "Player name is required"}), 400
    if len(name) > MAX_NAME_LENGTH or not name.isprintable():
        return jsonify({"error": f"Player name must be {MAX_NAME_LENGTH} characters or fewer, "
                                 "with no special control characters"}), 400

    try:
        opening = float(data.get("opening_balance", 0))
    except (ValueError, TypeError, OverflowError):
        return jsonify({"error": "Invalid opening balance"}), 400
    if not math.isfinite(opening) or not 0 <= opening <= MAX_OPENING_BALANCE:
        return jsonify({"error": f"Opening balance must be between R0 and R{MAX_OPENING_BALANCE}"}), 400
    opening = round(opening, 2)

    conn = None
    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT name FROM players WHERE LOWER(name) = LOWER(%s)", (name,))
        existing = cur.fetchone()
        if existing:
            return jsonify({"error": f'"{existing["name"]}" already exists'}), 409

        # ON CONFLICT covers the same name being added twice at the same moment
        cur.execute(
            "INSERT INTO players (name, is_infinite, opening_balance) VALUES (%s, FALSE, %s) "
            "ON CONFLICT (name) DO NOTHING RETURNING id",
            (name, opening)
        )
        if not cur.fetchone():
            return jsonify({"error": f'"{name}" already exists'}), 409
        conn.commit()
        return jsonify({"name": name, "balance": opening}), 201
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


@app.route("/api/topup", methods=["POST"])
def add_topup():
    data       = request.json or {}
    name       = data.get("player_name", "").strip()
    note       = data.get("note", "Top-up").strip() or "Top-up"
    txn_date   = _parse_date(data.get("date", "")) or date.today()
    try:
        amount = float(data.get("amount", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid amount"}), 400
    if not name or amount <= 0:
        return jsonify({"error": "Invalid player or amount"}), 400

    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        p    = _get_player(cur, name)
        if not p:
            return jsonify({"error": f'Player "{name}" not found'}), 404

        cur.execute(
            "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
            "VALUES (%s, %s, %s, %s, 0)",
            (p["id"], txn_date, note, amount)
        )
        conn.commit()
        new_balance = _calc_balance(cur, p["id"], float(p["opening_balance"]))
        cur.close(); conn.close()
        return jsonify({"name": name, "new_balance": new_balance})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refund", methods=["POST"])
def add_refund():
    """Credit a single player's balance back (e.g. a mischarge or one-off refund)."""
    data       = request.json or {}
    name       = data.get("player_name", "").strip()
    note       = data.get("note", "Refund").strip() or "Refund"
    txn_date   = _parse_date(data.get("date", "")) or date.today()
    try:
        amount = float(data.get("amount", GAME_COST))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid amount"}), 400
    if not name or amount <= 0:
        return jsonify({"error": "Invalid player or amount"}), 400

    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        p    = _get_player(cur, name)
        if not p:
            return jsonify({"error": f'Player "{name}" not found'}), 404

        cur.execute(
            "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
            "VALUES (%s, %s, %s, %s, 0)",
            (p["id"], txn_date, note, amount)
        )
        conn.commit()
        new_balance = _calc_balance(cur, p["id"], float(p["opening_balance"]))
        cur.close(); conn.close()
        return jsonify({"name": name, "new_balance": new_balance})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/refund-game", methods=["POST"])
def refund_game():
    """
    Refund the game fee to every player who paid by balance for a given game
    (e.g. the game was cancelled). Idempotent: a player already refunded for
    this game (matched by description) is skipped, not double-credited.
    Payload: { game_id: "2026-08-19", amount?: 35, note?: "..." }
    """
    data    = request.json or {}
    game_id = data.get("game_id", "").strip()
    if not game_id:
        return jsonify({"error": "game_id required"}), 400

    game_id_date = _parse_date(game_id)
    try:
        amount = float(data.get("amount", GAME_COST))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid amount"}), 400
    if amount <= 0:
        return jsonify({"error": "Amount must be greater than zero"}), 400

    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

        cur.execute(
            "SELECT player_name FROM games WHERE game_id = %s AND status = 'paid_balance' "
            "ORDER BY player_name",
            (game_id_date,)
        )
        names = [r["player_name"] for r in cur.fetchall()]
        if not names:
            return jsonify({"error": "No balance payments found for that game"}), 404

        note = data.get("note", "").strip() or f"Refund – game cancelled ({_iso_to_formatted(game_id)})"
        txn_date = date.today()
        results  = []

        for name in names:
            player = _get_player(cur, name)
            if not player:
                results.append({"name": name, "status": "not_found"})
                continue

            cur.execute(
                "SELECT 1 FROM transactions WHERE player_id = %s AND description = %s LIMIT 1",
                (player["id"], note)
            )
            if cur.fetchone():
                results.append({"name": name, "status": "already_refunded"})
                continue

            cur.execute(
                "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
                "VALUES (%s, %s, %s, %s, 0)",
                (player["id"], txn_date, note, amount)
            )
            new_bal = _calc_balance(cur, player["id"], float(player["opening_balance"]))
            results.append({"name": name, "status": "refunded", "new_balance": new_bal})

        conn.commit()
        cur.close(); conn.close()
        return jsonify({"results": results, "note": note})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/save-game", methods=["POST"])
def save_game():
    """
    Save the full roster for a game and process new balance deductions.
    Payload: { game_id: "2026-04-02", date: "Wednesday, 2 April 2026",
               players: [{name, status}] }
    Status values:
      "paid_balance" → deduct R35 from ledger (idempotent)
      "paid_cash"    → record only, no deduction
      "opted_in"     → record only, no deduction
    """
    data     = request.json or {}
    game_id  = data.get("game_id", "").strip()          # ISO date string
    date_str = data.get("date", "").strip()              # formatted display string
    players  = data.get("players", [])

    if not game_id:
        return jsonify({"error": "game_id required"}), 400

    game_id_date  = _parse_date(game_id)
    txn_date      = game_id_date or date.today()         # DATE for DB

    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

        # Fetch already-recorded statuses for idempotency
        cur.execute(
            "SELECT player_name, status FROM games WHERE game_id = %s",
            (game_id_date,)
        )
        existing = {r["player_name"]: r["status"] for r in cur.fetchall()}

        results = []

        for p in players:
            name   = str(p.get("name", "")).strip()
            status = str(p.get("status", "opted_in"))
            if not name:
                continue

            if name in INFINITE_BALANCE_PLAYERS:
                results.append({"name": name, "status": "organiser_skipped"})
                cur.execute(
                    "INSERT INTO games (game_id, game_date, player_name, status) VALUES (%s,%s,%s,%s) "
                    "ON CONFLICT (game_id, player_name) DO UPDATE SET game_date=EXCLUDED.game_date, status=EXCLUDED.status",
                    (game_id_date, txn_date, name, status)
                )
                continue

            if status == "paid_balance":
                if existing.get(name) == "paid_balance":
                    results.append({"name": name, "status": "already_deducted"})
                    cur.execute(
                        "INSERT INTO games (game_id, game_date, player_name, status) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (game_id, player_name) DO UPDATE SET game_date=EXCLUDED.game_date, status=EXCLUDED.status",
                        (game_id_date, txn_date, name, status)
                    )
                    continue

                player = _get_player(cur, name)
                if not player:
                    results.append({"name": name, "status": "not_found"})
                    continue

                bal = _calc_balance(cur, player["id"], float(player["opening_balance"]))
                if bal < GAME_COST:
                    results.append({"name": name, "status": "insufficient", "balance": bal})
                    continue

                cur.execute(
                    "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
                    "VALUES (%s, %s, %s, 0, %s)",
                    (player["id"], txn_date, f"Game – {date_str or game_id}", GAME_COST)
                )
                new_bal = round(bal - GAME_COST, 2)
                results.append({"name": name, "status": "ok", "new_balance": new_bal})

            else:
                results.append({"name": name, "status": "recorded"})

            cur.execute(
                "INSERT INTO games (game_id, game_date, player_name, status) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (game_id, player_name) DO UPDATE SET game_date=EXCLUDED.game_date, status=EXCLUDED.status",
                (game_id_date, txn_date, name, status)
            )

        conn.commit()
        cur.close(); conn.close()
        return jsonify({"results": results})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/game")
def get_game():
    """Return the roster for a game identified by its ISO date (game_id)."""
    game_id = request.args.get("game_id", "").strip()
    if not game_id:
        return jsonify({"players": []})

    try:
        conn         = get_db()
        cur          = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        game_id_date = _parse_date(game_id)
        cur.execute(
            "SELECT player_name AS name, status FROM games WHERE game_id = %s",
            (game_id_date,)
        )
        roster = [{"name": r["name"], "status": r["status"]} for r in cur.fetchall()]
        cur.close(); conn.close()
        return jsonify({"game_id": game_id, "players": roster})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/transfer", methods=["POST"])
def transfer_credit():
    """Transfer credit from one player to another."""
    data      = request.json or {}
    from_name = data.get("from_player", "").strip()
    to_name   = data.get("to_player",   "").strip()
    txn_date  = _parse_date(data.get("date", "")) or date.today()
    note      = data.get("note",  "").strip() or "Credit transfer"
    try:
        amount = float(data.get("amount", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid amount"}), 400

    if not from_name or not to_name:
        return jsonify({"error": "Both players are required"}), 400
    if from_name == to_name:
        return jsonify({"error": "Cannot transfer to the same player"}), 400
    if amount <= 0:
        return jsonify({"error": "Amount must be greater than zero"}), 400

    try:
        conn   = get_db()
        cur    = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        from_p = _get_player(cur, from_name)
        to_p   = _get_player(cur, to_name)

        if not from_p:
            return jsonify({"error": f"Player '{from_name}' not found"}), 400
        if not to_p:
            return jsonify({"error": f"Player '{to_name}' not found"}), 400

        from_bal = _calc_balance(cur, from_p["id"], float(from_p["opening_balance"]))
        to_bal   = _calc_balance(cur, to_p["id"],   float(to_p["opening_balance"]))

        if from_name not in INFINITE_BALANCE_PLAYERS and from_bal < amount:
            return jsonify({"error": f"{from_name} only has R{from_bal:.0f} — cannot transfer R{amount:.0f}"}), 400

        cur.execute(
            "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
            "VALUES (%s, %s, %s, 0, %s)",
            (from_p["id"], txn_date, f"{note} → {to_name}", amount)
        )
        cur.execute(
            "INSERT INTO transactions (player_id, txn_date, description, topup, deduction) "
            "VALUES (%s, %s, %s, %s, 0)",
            (to_p["id"], txn_date, f"{note} ← {from_name}", amount)
        )
        conn.commit()

        new_from_bal = round(from_bal - amount, 2)
        new_to_bal   = round(to_bal   + amount, 2)
        cur.close(); conn.close()
        return jsonify({
            "from": {"name": from_name, "old_balance": from_bal, "new_balance": new_from_bal},
            "to":   {"name": to_name,   "old_balance": to_bal,   "new_balance": new_to_bal},
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/healthz")
def healthz():
    """Kubernetes readiness probe — no DB round-trip."""
    return jsonify({"ok": True}), 200


@app.route("/api/status")
def get_status():
    """Full health check including DB connectivity."""
    try:
        conn = get_db()
        cur  = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM players")
        count = cur.fetchone()[0]
        cur.close(); conn.close()
        return jsonify({"db_ok": True, "player_count": count})
    except Exception as exc:
        return jsonify({"db_ok": False, "error": str(exc)}), 500


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("\n🟧🟧  SANLAM FIVES Server  🟧🟧")
    print("🗄️   Database: Supabase (PostgreSQL)")
    try:
        conn = get_db()
        cur  = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM players")
        n = cur.fetchone()[0]
        cur.close(); conn.close()
        print(f"✅  Connected — {n} players in DB")
    except Exception as e:
        print(f"❌  DB connection failed: {e}")
    print("🌐  Open   : http://localhost:5555\n")
    app.run(host="0.0.0.0", port=5555, debug=False)
