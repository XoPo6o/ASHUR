#!/usr/bin/env python3
"""Build a public, sanitized ASHUR Paper dashboard snapshot from server status and SQLite."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path


def parse_time(value):
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat()


def trade_statistics(conn, strategy_ids):
    result = []
    for sid in strategy_ids:
        rows = conn.execute(
            """SELECT pnl,fees,opened_at,closed_at FROM shadow_trades
               WHERE strategy_id=? ORDER BY closed_at,id""",
            (sid,),
        ).fetchall()
        pnls = [float(row["pnl"]) for row in rows]
        wins = sum(value > 0 for value in pnls)
        losses = sum(value < 0 for value in pnls)
        flats = len(pnls) - wins - losses
        positive_net_pnl = sum(value for value in pnls if value > 0)
        negative_net_pnl = abs(sum(value for value in pnls if value < 0))
        holds = []
        for row in rows:
            opened, closed = parse_time(row["opened_at"]), parse_time(row["closed_at"])
            if opened and closed:
                holds.append(max(0.0, (closed - opened).total_seconds() / 60))
        win_streak = loss_streak = max_win_streak = max_loss_streak = 0
        for value in pnls:
            if value > 0:
                win_streak += 1
                loss_streak = 0
            elif value < 0:
                loss_streak += 1
                win_streak = 0
            else:
                win_streak = loss_streak = 0
            max_win_streak = max(max_win_streak, win_streak)
            max_loss_streak = max(max_loss_streak, loss_streak)
        result.append({
            "strategy_id": sid,
            "closed_trades": len(rows),
            "wins": wins,
            "losses": losses,
            "flats": flats,
            "win_rate_pct": wins / len(rows) * 100 if rows else None,
            "positive_net_pnl": round(positive_net_pnl, 8),
            "negative_net_pnl": round(negative_net_pnl, 8),
            "net_profit_factor": round(positive_net_pnl / negative_net_pnl, 6) if negative_net_pnl else None,
            "average_net_win": round(positive_net_pnl / wins, 8) if wins else None,
            "average_net_loss": round(-negative_net_pnl / losses, 8) if losses else None,
            "fees": round(sum(float(row["fees"]) for row in rows), 8),
            "best_trade": round(max(pnls), 8) if pnls else None,
            "worst_trade": round(min(pnls), 8) if pnls else None,
            "average_hold_minutes": round(sum(holds) / len(holds), 2) if holds else None,
            "max_win_streak": max_win_streak,
            "max_loss_streak": max_loss_streak,
        })
    return result


def build_snapshot(status, resources, conn, generated_at=None):
    generated = generated_at or datetime.now(timezone.utc)
    if status.get("mode") != "PAPER_ONLY":
        raise ValueError("Refusing to publish a non-PAPER_ONLY status")
    accounts = status.get("accounts")
    if not isinstance(accounts, list) or len(accounts) != 6:
        raise ValueError("Expected exactly six Paper strategy accounts")
    source_updated = parse_time(status.get("updated_at"))
    if source_updated is None:
        raise ValueError("Worker status has no valid updated_at timestamp")
    heartbeat_delta = (generated - source_updated).total_seconds()
    if heartbeat_delta < 0:
        raise ValueError("Worker status timestamp is in the future; refusing unverified snapshot")
    source_age = int(heartbeat_delta)
    if source_age > 900:
        raise ValueError(f"Worker status is stale ({source_age}s > 900s)")
    health = status.get("worker_health") or {}
    if not health:
        raise ValueError("Worker health block is missing; refusing unverified snapshot")
    if (
        health.get("all_strategies_ok") is not True
        or health.get("successful_strategies") != 6
        or health.get("error_count") != 0
    ):
        raise ValueError("Worker strategy health is degraded; refusing to publish snapshot")
    if (
        health.get("all_protections_ok") is not True
        or health.get("protection_degraded_positions") != 0
        or health.get("protection_degraded_strategies") != 0
    ):
        raise ValueError("Worker protection health is degraded; refusing to publish snapshot")
    server_attributes = resources.get("attributes", resources)
    server_state = server_attributes.get("current_state", "unknown")
    if server_state != "running":
        raise ValueError("SillyDev server is not running: " + str(server_state))
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise ValueError("SQLite integrity check failed: " + str(integrity))
    required = {"shadow_accounts", "shadow_positions", "shadow_trades", "shadow_events", "shadow_marks"}
    present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = sorted(required - present)
    if missing:
        raise ValueError("Missing required SQLite tables: " + ", ".join(missing))

    strategy_ids = [str(account["strategy_id"]) for account in accounts]
    if len(set(strategy_ids)) != 6:
        raise ValueError("Strategy IDs must be unique")
    trade_stats = trade_statistics(conn, strategy_ids)
    db_closed_trades = int(conn.execute("SELECT COUNT(*) FROM shadow_trades").fetchone()[0])
    status_closed_trades = sum(int(account.get("trades", 0)) for account in accounts)
    if db_closed_trades != status_closed_trades:
        raise ValueError(
            f"Trade ledger mismatch: status={status_closed_trades}, SQLite={db_closed_trades}"
        )
    db_realized_pnl = float(conn.execute("SELECT COALESCE(SUM(pnl),0) FROM shadow_trades").fetchone()[0])
    status_realized_pnl = sum(float(account.get("realized_pnl", 0)) for account in accounts)
    if abs(db_realized_pnl - status_realized_pnl) > 0.03:
        raise ValueError(
            f"Realized P&L mismatch: status={status_realized_pnl:.4f}, SQLite={db_realized_pnl:.4f}"
        )
    db_fees = float(conn.execute("SELECT COALESCE(SUM(fees),0) FROM shadow_trades").fetchone()[0])
    status_fees = sum(float(account.get("fees", 0)) for account in accounts)
    if abs(db_fees - status_fees) > 0.03:
        raise ValueError(
            f"Fee ledger mismatch: status={status_fees:.4f}, SQLite={db_fees:.4f}"
        )
    positions = [dict(row) for row in conn.execute(
        """SELECT strategy_id,symbol,qty,entry,stop,target,opened_at
           FROM shadow_positions ORDER BY strategy_id"""
    )]
    closed_trades = [dict(row) for row in conn.execute(
        """SELECT id,strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at
           FROM shadow_trades ORDER BY closed_at,id"""
    )]
    event_names = (
        "OPEN", "CLOSE", "ERROR", "INTRABAR_DATA_WARNING", "INTRABAR_GAP_RESET",
        "INTRABAR_EXIT", "ENTRY_BLOCKED", "ENTRY_REJECTED", "ENTRY_ATTEMPT",
        "RAW_ENTRY_SIGNAL", "NEWS_GATE_PASS", "NEWS_GATE_VETO", "NEWS_VETO",
    )
    placeholders = ",".join("?" for _ in event_names)
    recent_events = [dict(row) for row in conn.execute(
        f"""SELECT id,created_at,strategy_id,event FROM shadow_events
            WHERE event IN ({placeholders}) ORDER BY id DESC LIMIT 100""",
        event_names,
    )]
    total_trades = conn.execute("SELECT COUNT(*) FROM shadow_trades").fetchone()[0]
    total_events = conn.execute("SELECT COUNT(*) FROM shadow_events").fetchone()[0]
    snapshot = {
        "schema_version": 2,
        "generated_at": stamp(generated),
        "source_updated_at": stamp(source_updated),
        "source_heartbeat_age_seconds": source_age,
        "mode": "PAPER_ONLY",
        "server_state": server_attributes.get("current_state", "unknown"),
        "experiment": status.get("experiment") or {},
        "worker_health": health,
        "news_intelligence": status.get("news_intelligence") or {},
        "signal_diagnostics": status.get("signal_diagnostics") or {},
        "accounts": accounts,
        "trade_stats": trade_stats,
        "open_positions": positions,
        "closed_trades": closed_trades,
        "recent_events": list(reversed(recent_events)),
        "ledger": {
            "integrity": integrity,
            "closed_trades_included": len(closed_trades),
            "recent_events_included": len(recent_events),
            "total_closed_trades": int(total_trades),
            "total_events": int(total_events),
        },
    }
    return snapshot


def update_history(history, snapshot, retention_days=90):
    history = history if isinstance(history, dict) else {}
    points = list(history.get("points") or [])
    source_time = snapshot["source_updated_at"]
    if not points or points[-1].get("source_updated_at") != source_time:
        accounts = snapshot["accounts"]
        points.append({
            "generated_at": snapshot["generated_at"],
            "source_updated_at": source_time,
            "total_equity": round(sum(float(a.get("equity", 0)) for a in accounts), 4),
            "total_net_pnl": round(sum(float(a.get("net_pnl", 0)) for a in accounts), 4),
            "closed_trades": snapshot["ledger"]["total_closed_trades"],
            "accounts": [{
                "strategy_id": a["strategy_id"],
                "equity": float(a.get("equity", 0)),
                "net_pnl": float(a.get("net_pnl", 0)),
                "return_pct": float(a.get("return_pct", 0)),
                "last_price": float(a.get("last_price", 0)),
                "symbol": a.get("symbol", ""),
            } for a in accounts],
        })
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    kept = []
    for point in points:
        point_time = parse_time(point.get("generated_at"))
        if point_time and point_time >= cutoff:
            kept.append(point)
    if points and not kept:
        kept = points[-1:]
    return {
        "schema_version": 1,
        "retention_days": retention_days,
        "points": kept,
        "history_started_at": kept[0].get("generated_at") if kept else None,
        "last_updated_at": snapshot["generated_at"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", required=True)
    parser.add_argument("--resources", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--history", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    status = json.loads(Path(args.status).read_text(encoding="utf-8"))
    resources = json.loads(Path(args.resources).read_text(encoding="utf-8"))
    history = json.loads(Path(args.history).read_text(encoding="utf-8"))
    with sqlite3.connect(args.db) as conn:
        conn.row_factory = sqlite3.Row
        snapshot = build_snapshot(status, resources, conn)
    updated_history = update_history(history, snapshot)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "wall-data.json").write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    (output / "wall-history.json").write_text(json.dumps(updated_history, indent=2) + "\n", encoding="utf-8")
    print("WALL_SNAPSHOT_OK", snapshot["generated_at"], "strategies=", len(snapshot["accounts"]),
          "closed_trades=", snapshot["ledger"]["total_closed_trades"],
          "signal_telemetry=", bool(snapshot["signal_diagnostics"]))


if __name__ == "__main__":
    main()
