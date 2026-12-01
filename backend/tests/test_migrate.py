"""Unit tests for database migration and seed runner (app.migrate)."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app import migrate


class _FakeResult:
    def __init__(self, rows=None):
        self._rows = rows or []

    def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, applied_versions=None):
        self.executed = []
        self._applied = [{"version": v} for v in (applied_versions or [])]

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if "SELECT version FROM schema_migrations" in sql:
            return _FakeResult(self._applied)
        return _FakeResult()


def test_apply_migrations_acquires_and_releases_advisory_lock(monkeypatch):
    lock_conn = _FakeConn()

    @contextmanager
    def _fake_conn():
        yield lock_conn

    fake_pool = MagicMock()
    fake_pool.connection = _fake_conn
    monkeypatch.setattr(migrate.db, "get_pool", lambda: fake_pool)
    monkeypatch.setattr(migrate, "_apply_pending", lambda: ["01_schema.sql"])

    result = migrate.apply_migrations()
    assert result == ["01_schema.sql"]
    assert lock_conn.executed[0][0] == "SELECT pg_advisory_lock(%s)"
    assert lock_conn.executed[0][1] == (migrate._MIGRATION_LOCK,)
    assert lock_conn.executed[1][0] == "SELECT pg_advisory_unlock(%s)"
    assert lock_conn.executed[1][1] == (migrate._MIGRATION_LOCK,)


def test_apply_migrations_unlocks_even_on_error(monkeypatch):
    lock_conn = _FakeConn()

    @contextmanager
    def _fake_conn():
        yield lock_conn

    fake_pool = MagicMock()
    fake_pool.connection = _fake_conn
    monkeypatch.setattr(migrate.db, "get_pool", lambda: fake_pool)

    def _boom():
        raise RuntimeError("migration failed")

    monkeypatch.setattr(migrate, "_apply_pending", _boom)

    try:
        migrate.apply_migrations()
        raise AssertionError("Expected RuntimeError")
    except RuntimeError:
        pass

    assert len(lock_conn.executed) == 2
    assert lock_conn.executed[1][0] == "SELECT pg_advisory_unlock(%s)"


def test_apply_pending_applies_new_migrations_and_seeds_in_development(tmp_path, monkeypatch):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    (mig_dir / "01_init.sql").write_text("CREATE TABLE t1 (id INT);", encoding="utf-8")
    (mig_dir / "02_extra.sql").write_text("CREATE TABLE t2 (id INT);", encoding="utf-8")

    seeds_dir = tmp_path / "seeds"
    (seeds_dir / "reference").mkdir(parents=True)
    (seeds_dir / "demo").mkdir(parents=True)
    (seeds_dir / "reference" / "10_ref.sql").write_text("INSERT INTO t1 VALUES (1);", encoding="utf-8")
    (seeds_dir / "demo" / "20_demo.sql").write_text("INSERT INTO t2 VALUES (2);", encoding="utf-8")

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", mig_dir)
    monkeypatch.setattr(migrate, "SEEDS_DIR", seeds_dir)
    monkeypatch.setattr(migrate, "get_settings", lambda: SimpleNamespace(app_env="development"))

    fake_conn = _FakeConn(applied_versions=["01_init.sql"])

    @contextmanager
    def _fake_tx():
        yield fake_conn

    with patch.object(migrate.db, "transaction", _fake_tx):
        applied = migrate._apply_pending()

    assert applied == [
        "02_extra.sql",
        "seeds/reference/10_ref.sql",
        "seeds/demo/20_demo.sql",
    ]
    recorded_versions = [params[0] for sql, params in fake_conn.executed if "INSERT INTO schema_migrations" in sql]
    assert recorded_versions == applied


def test_apply_pending_skips_demo_seeds_in_production_and_already_applied(tmp_path, monkeypatch):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    (mig_dir / "01_init.sql").write_text("CREATE TABLE t1 (id INT);", encoding="utf-8")

    seeds_dir = tmp_path / "seeds"
    (seeds_dir / "reference").mkdir(parents=True)
    (seeds_dir / "demo").mkdir(parents=True)
    (seeds_dir / "reference" / "10_ref.sql").write_text("INSERT INTO t1 VALUES (1);", encoding="utf-8")
    (seeds_dir / "demo" / "20_demo.sql").write_text("INSERT INTO t1 VALUES (2);", encoding="utf-8")

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", mig_dir)
    monkeypatch.setattr(migrate, "SEEDS_DIR", seeds_dir)
    monkeypatch.setattr(migrate, "get_settings", lambda: SimpleNamespace(app_env="production"))

    fake_conn = _FakeConn(applied_versions=["01_init.sql", "seeds/reference/10_ref.sql"])

    @contextmanager
    def _fake_tx():
        yield fake_conn

    with patch.object(migrate.db, "transaction", _fake_tx):
        applied = migrate._apply_pending()

    assert applied == []
