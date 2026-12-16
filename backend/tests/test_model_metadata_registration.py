"""Alembic imports models alone; application routes must not supply metadata."""
import os
import subprocess
import sys


def test_standalone_metadata_preserves_existing_table_and_index():
    result = subprocess.run([sys.executable, "-c", """
import app.models
from app.core.database import Base
assert 'background_jobs' in Base.metadata.tables
indexes = Base.metadata.tables['change_requests'].indexes
assert any(i.name == 'ix_change_requests_status' and
           [c.name for c in i.columns] == ['status'] and not i.unique for i in indexes)
"""], capture_output=True, text=True, env=os.environ.copy())
    assert result.returncode == 0, result.stderr
