"""Read-only forensic report for an explicitly supplied ASHUR SQLite snapshot.

No default database path is used. The caller must supply a snapshot path.
"""
import argparse
import json
import sqlite3
from pathlib import Path


def connect_readonly(database_path):
    """Open an existing SQLite file in read-only/query-only mode."""
    path = Path(database_path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("database_path must point to an existing file")
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def _has_table(connection, name):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _scalar(connection, sql):
    row = connection.execute(sql).fetchone()
    return row[0] if row else 0


def audit_database(database_path):
    """Return counts and coverage from a read-only database snapshot."""
    connection = connect_readonly(database_path)
    try:
        required = ("shadow_trades", "shadow_events")
        missing = [name for name in required if not _has_table(connection, name)]
        if missing:
            raise ValueError("missing required tables: " + ", ".join(missing))

        integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
        trade_total = connection.execute(
            """SELECT COUNT(*) AS count, COALESCE(SUM(pnl),0) AS net_pnl,
                      COALESCE(SUM(fees),0) AS fees,
                      MIN(opened_at) AS first_opened_at,
                      MAX(closed_at) AS last_closed_at
               FROM shadow_trades"""
        ).fetchone()
        by_strategy = [
            dict(row) for row in connection.execute(
                """SELECT strategy_id, COUNT(*) AS closed_trades,
                          COALESCE(SUM(pnl),0) AS net_pnl,
                          COALESCE(SUM(fees),0) AS fees,
                          MIN(opened_at) AS first_opened_at,
                          MAX(closed_at) AS last_closed_at
                   FROM shadow_trades GROUP BY strategy_id ORDER BY strategy_id"""
            )
        ]

        veto_event_rows = connection.execute(
            "SELECT strategy_id, details FROM shadow_events WHERE event='NEWS_VETO'"
        ).fetchall()
        event_pairs = set()
        event_rows_missing_news_id = 0
        for event_row in veto_event_rows:
            fields = {}
            for part in str(event_row["details"]).split("; "):
                if "=" in part:
                    key, value = part.split("=", 1)
                    fields[key] = value
            news_id = fields.get("news_id")
            if news_id and news_id != "unknown":
                event_pairs.add((event_row["strategy_id"], news_id))
            else:
                event_rows_missing_news_id += 1

        result = {
            "database_path": str(Path(database_path).expanduser().resolve()),
            "read_only": True,
            "integrity_check": integrity,
            "trades": {
                "closed_trades": int(trade_total["count"]),
                "net_pnl": float(trade_total["net_pnl"]),
                "fees": float(trade_total["fees"]),
                "first_opened_at": trade_total["first_opened_at"],
                "last_closed_at": trade_total["last_closed_at"],
                "by_strategy": by_strategy,
            },
            "news": {
                "news_items_table_present": _has_table(connection, "news_items"),
                "veto_outcomes_table_present": _has_table(connection, "news_veto_outcomes"),
                "collection_runs_table_present": _has_table(connection, "news_collection_runs"),
                "news_veto_events": len(veto_event_rows),
                "unique_veto_strategy_headline_pairs": len(event_pairs),
                "veto_event_rows_missing_news_id": event_rows_missing_news_id,
                "veto_pairs_missing_outcome": None,
                "outcome_pairs_without_veto_event": None,
                "veto_outcome_rows": None,
                "measured_1h": None,
                "measured_4h": None,
                "measured_24h": None,
                "avg_legacy_long_return_1h": None,
                "avg_legacy_long_return_4h": None,
                "avg_legacy_long_return_24h": None,
                "unmatched_news_rows": None,
                "news_items": None,
                "unique_news_urls": None,
                "collection_runs": None,
                "collection_feed_errors": None,
            },
        }

        if result["news"]["news_items_table_present"]:
            result["news"]["news_items"] = int(_scalar(connection, "SELECT COUNT(*) FROM news_items"))
            result["news"]["unique_news_urls"] = int(_scalar(connection, "SELECT COUNT(DISTINCT url) FROM news_items"))

        if result["news"]["veto_outcomes_table_present"]:
            row = connection.execute(
                """SELECT COUNT(*) AS total,
                          SUM(return_1h IS NOT NULL) AS measured_1h,
                          SUM(return_4h IS NOT NULL) AS measured_4h,
                          SUM(return_24h IS NOT NULL) AS measured_24h,
                          AVG(return_1h) AS avg_1h,
                          AVG(return_4h) AS avg_4h,
                          AVG(return_24h) AS avg_24h
                   FROM news_veto_outcomes"""
            ).fetchone()
            result["news"].update({
                "veto_outcome_rows": int(row["total"] or 0),
                "measured_1h": int(row["measured_1h"] or 0),
                "measured_4h": int(row["measured_4h"] or 0),
                "measured_24h": int(row["measured_24h"] or 0),
                "avg_legacy_long_return_1h": row["avg_1h"],
                "avg_legacy_long_return_4h": row["avg_4h"],
                "avg_legacy_long_return_24h": row["avg_24h"],
            })
            outcome_pairs = set(
                (row["strategy_id"], row["news_id"])
                for row in connection.execute(
                    "SELECT DISTINCT strategy_id, news_id FROM news_veto_outcomes"
                )
            )
            result["news"]["veto_pairs_missing_outcome"] = len(event_pairs - outcome_pairs)
            result["news"]["outcome_pairs_without_veto_event"] = len(outcome_pairs - event_pairs)
            if result["news"]["news_items_table_present"]:
                result["news"]["unmatched_news_rows"] = int(_scalar(
                    connection,
                    """SELECT COUNT(*) FROM news_veto_outcomes v
                       LEFT JOIN news_items n ON n.id=v.news_id
                       WHERE n.id IS NULL"""
                ))

        if result["news"]["collection_runs_table_present"]:
            row = connection.execute(
                """SELECT COUNT(*) AS runs, COALESCE(SUM(error_count),0) AS errors
                   FROM news_collection_runs"""
            ).fetchone()
            result["news"]["collection_runs"] = int(row["runs"])
            result["news"]["collection_feed_errors"] = int(row["errors"])

        return result
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description="Read-only ASHUR paper/news ledger audit")
    parser.add_argument("--database", required=True,
                        help="path to an explicitly supplied SQLite snapshot (never defaults to the live DB)")
    args = parser.parse_args()
    print(json.dumps(audit_database(args.database), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
