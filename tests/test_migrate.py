"""migration runner against a fake connection that models schema_migrations in memory."""

from rag import migrate


class FakeConn:
    def __init__(self, has_users=False, recorded=()):
        self.recorded = list(recorded)
        self.has_users = has_users
        self.ran = []
        self._last = None

    def execute(self, sql, params=None):
        self._last = None
        if sql.startswith("SELECT name FROM schema_migrations"):
            self._last = [(n,) for n in self.recorded]
        elif "to_regclass" in sql:
            self._last = [(self.has_users,)]
        elif sql.startswith("INSERT INTO schema_migrations"):
            self.recorded.append(params[0])
        elif not sql.startswith(("SELECT pg_advisory", "CREATE TABLE IF NOT EXISTS schema_migrations")):
            self.ran.append(sql)
        return self

    def fetchall(self):
        return self._last

    def fetchone(self):
        return self._last[0]

    def commit(self):
        pass


def files(tmp_path, names=("001_a.sql", "002_b.sql")):
    out = []
    for n in names:
        p = tmp_path / n
        p.write_text(f"-- {n}")
        out.append(p)
    return out


def test_applies_in_order_then_is_a_noop(tmp_path):
    fs, conn = files(tmp_path), FakeConn()
    assert migrate.apply_pending(conn, fs) == ["001_a.sql", "002_b.sql"]
    assert conn.ran == ["-- 001_a.sql", "-- 002_b.sql"]
    assert migrate.apply_pending(conn, fs) == []
    assert len(conn.ran) == 2


def test_only_new_files_run(tmp_path):
    fs = files(tmp_path, ("001_a.sql", "002_b.sql", "003_c.sql"))
    conn = FakeConn(recorded=["001_a.sql", "002_b.sql"])
    assert migrate.apply_pending(conn, fs) == ["003_c.sql"]


def test_existing_schema_is_baselined_not_rerun(tmp_path):
    fs, conn = files(tmp_path), FakeConn(has_users=True)
    assert migrate.apply_pending(conn, fs) == ["001_a.sql", "002_b.sql"]
    assert conn.ran == []
    assert conn.recorded == ["001_a.sql", "002_b.sql"]


def test_real_migration_files_are_sorted():
    names = [f.name for f in migrate.migration_files()]
    assert names == sorted(names) and names[0].startswith("001")
