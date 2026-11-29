import os
import tempfile

import pytest

# Tests must never write mission data (phone numbers, transcripts) into the repo: use a throwaway database.
# Set before any app module is imported, because main.py opens the store at import time.
os.environ["KURAL_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="kural-test-"), "kural.db")


@pytest.fixture(autouse=True)
def _fast_transcript_settle(monkeypatch):
    monkeypatch.setenv("HELP_TRANSCRIPT_SETTLE_S", "0")
