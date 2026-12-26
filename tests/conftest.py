# Keep real monitoring keys of the shell away from every test.

import os

import pytest


# Remove the LANGFUSE_* variables so that no test sends traces with real keys.
@pytest.fixture(autouse=True)
def no_langfuse_variables(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith("LANGFUSE_"):
            monkeypatch.delenv(name)
