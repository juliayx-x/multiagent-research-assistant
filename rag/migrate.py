"""applies db/init/*.sql to a database, once each, and remembers which ones ran.

docker-entrypoint-initdb.d only exists for the local postgres container; azure's managed postgres
runs nothing on its own. run with: python -m rag.migrate (a container job in azure, `make migrate` locally).
a database that was created by the local initdb (tables exist, nothing recorded) is baselined: the
files are marked applied without running them again."""

import logging
import sys
from pathlib import Path

import psycopg

from rag.config import ROOT, settings

log = logging.getLogger("migrate")

MIGRATIONS_DIR = ROOT / "db" / "init"
LOCK_ID = 727_001  # advisory lock, so two migrate jobs at once cannot interleave

CREATE_TABLE = "CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    return sorted(directory.glob("*.sql"))


def apply_pending(conn, files: list[Path]) -> list[str]:
    """runs the files that are not recorded yet, in name order, each in its own transaction.
    returns the names it applied (or baselined). conn is a psycopg connection or a fake with execute/commit."""
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
    try:
        conn.execute(CREATE_TABLE)
        conn.commit()
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations").fetchall()}
        if not done and conn.execute("SELECT to_regclass('public.users') IS NOT NULL").fetchone()[0]:
            log.info("existing schema without history: baselining %d file(s)", len(files))
            for f in files:
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            conn.commit()
            return [f.name for f in files]
        applied = []
        for f in files:
            if f.name in done:
                continue
            log.info("applying %s", f.name)
            conn.execute(f.read_text())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            conn.commit()
            applied.append(f.name)
        return applied
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
        conn.commit()


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s")
    files = migration_files()
    with psycopg.connect(settings.database_url) as conn:
        applied = apply_pending(conn, files)
    log.info("applied %d file(s): %s", len(applied), ", ".join(applied) or "nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
