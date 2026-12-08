from pathlib import Path  # يستورد كلاس (Path) للتحقق من نوع المسارات

from config.logging import setup_logging  # يستورد دالة ضبط الـ (logging) من (config/logging.py)
from config.settings import BASE_DIR, get_settings  # يستورد مسار الجذر ودالة جلب الإعدادات من (config/settings.py)


# دالة اختبار مبدئي (smoke test) تتحقق من سلامة الـ (logging)، الإعدادات، المسارات، وثوابت التقطيع
def test_smoke_settings_and_paths() -> None:  # تعرّف دالة اختبار يلتقطها (pytest) تلقائياً
    setup_logging("INFO")  # تشغل ضبط الـ (logging) بمستوى (INFO) للتأكد من عدم حدوث خطأ
    settings = get_settings()  # تحمل إعدادات المشروع في متغير (settings)

    assert BASE_DIR.exists()  # تتأكد أن مجلد جذر المشروع (Sanad) موجود فعلياً على القرص
    assert isinstance(settings.raw_data_dir, Path)  # تتأكد أن مسار البيانات الخام من نوع (Path)
    assert isinstance(settings.held_out_dir, Path)  # تتأكد أن مسار البيانات المعزولة من نوع (Path)
    assert isinstance(settings.processed_data_dir, Path)  # تتأكد أن مسار البيانات المعالجة من نوع (Path)
    assert settings.max_article_chars > settings.chunk_overlap_chars  # تتأكد أن طول المادة الأقصى أكبر من التداخل (overlap)
