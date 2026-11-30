"""Regression: a forked RQ work-horse must not reuse the parent's pooled DB connections."""
import os
import sys

import pytest
import sqlalchemy as sa

from app.core import db as dbmod


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "fork"), reason="needs fork")
def test_forked_child_builds_its_own_engine_and_parent_keeps_working():
    parent_engine = dbmod.get_engine()
    with dbmod.SessionLocal() as db:
        db.execute(sa.text("SELECT 1"))
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:  # child: must get a different engine object, and it must work
        os.close(r)
        try:
            child_engine = dbmod.get_engine()
            with dbmod.SessionLocal() as db:
                ok = db.execute(sa.text("SELECT 1")).scalar() == 1
            os.write(w, b"1" if ok and child_engine is not parent_engine else b"0")
        except Exception:
            os.write(w, b"0")
        finally:
            os._exit(0)
    os.close(w)
    result = os.read(r, 1)
    os.waitpid(pid, 0)
    assert result == b"1"
    assert dbmod.get_engine() is parent_engine  # parent untouched
    with dbmod.SessionLocal() as db:
        assert db.execute(sa.text("SELECT 1")).scalar() == 1


def test_worker_has_no_sweeper_thread():
    import inspect

    from app.worker import run

    src = inspect.getsource(run)
    assert "threading.Thread" not in src and 'get_context("spawn")' in src
