# Keep real monitoring keys and real waiting away from every test.

import os
import pytest
from model import llm_client


# Remove the LANGFUSE_* variables so that no test sends traces with real keys.
@pytest.fixture(autouse=True)
def no_langfuse_variables(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith("LANGFUSE_"):
            monkeypatch.delenv(name)


# Try the busy models again at once, without the real rest.
@pytest.fixture(autouse=True)
def no_busy_rest(monkeypatch):
    monkeypatch.setattr(llm_client, "BUSY_WAIT_SECONDS", 0)
