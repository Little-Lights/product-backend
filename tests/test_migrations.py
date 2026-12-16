import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "a0b1c2d3e4f5"


def _script() -> ScriptDirectory:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return ScriptDirectory.from_config(config)


def test_single_head_and_single_baseline_root() -> None:
    script = _script()
    assert len(script.get_heads()) == 1
    assert script.get_bases() == [BASELINE]


def test_alembic_ini_holds_no_real_database_url() -> None:
    lines = (ROOT / "alembic.ini").read_text(encoding="utf-8").splitlines()
    urls = [line for line in lines if line.strip().startswith("sqlalchemy.url")]
    assert urls, "alembic.ini should keep a placeholder sqlalchemy.url"
    for line in urls:
        assert "@" not in line and "render.com" not in line


def _alembic(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_alembic_refuses_to_run_without_database_url() -> None:
    result = _alembic("", "current")
    assert result.returncode != 0
    assert "DATABASE_URL is not set" in result.stderr


def _local_test_database() -> tuple[str, str] | None:
    """Return (admin_url, test_url) built from .env's local database, or None."""
    value = dotenv_values(ROOT / ".env").get("DATABASE_URL")
    if not value:
        return None
    url = make_url(value)
    if url.host not in ("localhost", "127.0.0.1") or not url.database:
        return None
    name = url.database if url.database.endswith("_test") else f"{url.database}_test"
    admin = url.set(database="postgres").render_as_string(hide_password=False)
    test = url.set(database=name).render_as_string(hide_password=False)
    return admin, test


def test_upgrade_downgrade_upgrade_on_empty_postgres() -> None:
    urls = _local_test_database()
    if urls is None:
        pytest.skip("no local Postgres DATABASE_URL in .env")
    admin_url, test_url = urls
    name = make_url(test_url).database
    assert name is not None and name.endswith("_test")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as error:  # Postgres not running
        pytest.skip(f"local Postgres not reachable: {type(error).__name__}")
    try:
        for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"], ["check"]):
            result = _alembic(test_url, *args)
            assert result.returncode == 0, f"alembic {' '.join(args)}\n{result.stderr[-1500:]}"
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()
