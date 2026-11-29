import os
import tempfile

import pytest

# Tests must never write mission data (phone numbers, transcripts) into the repo: use a throwaway database.
# Set before any app module is imported, because main.py opens the store at import time.
os.environ["KURAL_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="kural-test-"), "kural.db")
# Tests exercise the real-call code paths with fake adapters; simulated calls are opted into per test.
for _name in ("EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_ACCOUNT_SID", "EXOTEL_NUMBER"):
    os.environ.setdefault(_name, "test")
os.environ.pop("HELP_SIMULATE_CALLS", None)


@pytest.fixture(autouse=True)
def _fast_transcript_settle(monkeypatch):
    monkeypatch.setenv("HELP_TRANSCRIPT_SETTLE_S", "0")
