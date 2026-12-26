# A quick test that the project setup works.

from pathlib import Path

from config.logging import setup_logging
from config.settings import BASE_DIR, get_settings


# Check logging, settings, paths and chunk limits.
def test_smoke_settings_and_paths() -> None:
    setup_logging("INFO")
    settings = get_settings()

    assert BASE_DIR.exists()
    assert isinstance(settings.raw_data_dir, Path)
    assert isinstance(settings.held_out_dir, Path)
    assert isinstance(settings.processed_data_dir, Path)
    assert 0 < settings.max_overlap_tokens <= settings.max_chunk_tokens * 0.15
