from pathlib import Path  # يستورد كلاس (Path) للتحقق من نوع المسارات

from config.logging import setup_logging  # يستورد دالة ضبط الـ (logging) من (config/logging.py)
from config.settings import BASE_DIR, get_settings  # يستورد مسار الجذر ودالة جلب الإعدادات من (config/settings.py)


# دالة اختبار مبدئي (smoke test) تتحقق من سلامة الـ (logging)، الإعدادات، المسارات، وثوابت التقطيع
def test_smoke_settings_and_paths() -> None:
    setup_logging("INFO")
    settings = get_settings()

    assert BASE_DIR.exists()
    assert isinstance(settings.raw_data_dir, Path)
    assert isinstance(settings.held_out_dir, Path)
    assert isinstance(settings.processed_data_dir, Path)
    assert 0 < settings.max_overlap_tokens <= settings.max_chunk_tokens * 0.15
