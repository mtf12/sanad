from pathlib import Path  # يستورد كلاس (Path) للتعامل مع مسارات الملفات والمجلدات بشكل آمن عبر الأنظمة
from pydantic_settings import BaseSettings, SettingsConfigDict  # يستورد أدوات قراءة الإعدادات من ملف البيئة (.env) والتحقق منها

BASE_DIR = Path(__file__).resolve().parent.parent  # يحدد مسار الفولدر الرئيسي للمشروع (Sanad/) بالصعود مستويين من (config/settings.py)


# دالة مساعدة ترجع قاموس إعدادات (SettingsConfigDict) لربط (Settings) بملف (.env)
def build_settings_config() -> SettingsConfigDict:  # تعرّف دالة ترجع كائن (SettingsConfigDict)
    return SettingsConfigDict(  # تنشئ وتعيد قاموس إعدادات (Pydantic Settings)
        env_file=BASE_DIR / ".env",  # تحدد مسار ملف البيئة (.env) داخل جذر المشروع
        env_file_encoding="utf-8",  # تحدد ترميز قراءة ملف (.env) إلى (UTF-8) لدعم الحروف العربية
        extra="ignore",  # تتجاهل أي متغيرات إضافية موجودة في (.env) وغير معرفة في الكلاس
    )  # تغلق استدعاء (SettingsConfigDict)


# كلاس يمثل إعدادات المرحلة الأولى للمشروع (البيئة، الـ logging، مسارات البيانات، وحدود تقطيع المواد)
class Settings(BaseSettings):  # يعرّف كلاس (Settings) وارثاً من (BaseSettings)
    model_config = build_settings_config()  # يضبط إعدادات التحميل عبر الدالة المساعدة بالأعلى

    app_env: str = "development"  # يحدد اسم بيئة التشغيل الافتراضية (development)
    log_level: str = "INFO"  # يحدد مستوى السجلات (logging) الافتراضي (INFO)

    raw_data_dir: Path = BASE_DIR / "data" / "raw"  # يحدد مسار مجلد ملفات القوانين الخام (PDF)
    held_out_dir: Path = BASE_DIR / "data" / "held_out"  # يحدد مسار مجلد القوانين المعزولة للاختبار النهائي
    processed_data_dir: Path = BASE_DIR / "data" / "processed"  # يحدد مسار حفظ البيانات المعالجة والمقطعة
    extracted_data_dir: Path = BASE_DIR / "data" / "processed" / "extracted"  # يحدد مسار حفظ النصوص المستخرجة من ملفات (PDF)

    embedding_model_path: Path = BASE_DIR.parent / "shared-models" / "bge-m3"  # يحدد مسار فولدر موديل الـ (embedding) المشترك جنب المشروع (قراءة بس)
    reranker_model_path: Path = BASE_DIR.parent / "shared-models" / "bge-reranker-v2-m3"  # يحدد مسار فولدر موديل الـ (reranker) المشترك (قراءة بس)
    site_laws_dir: Path = BASE_DIR / "data" / "site_laws"  # يحدد مسار صفحات القوانين المحفوظة من الموقع
    laws_data_dir: Path = BASE_DIR / "data" / "processed" / "laws"  # يحدد مسار ملف نضيف لكل قانون
    stopped_laws_path: Path = BASE_DIR / "data" / "processed" / "stopped_laws.json"  # يحدد مسار تقرير القوانين اللي وقفت
    pdf_text_dir: Path = BASE_DIR / "data" / "processed" / "pdf_text"  # يحدد مسار حفظ نص ملفات (PDF) الموقع علشان ما تتقريش تاني
    pdf_failures_path: Path = BASE_DIR / "data" / "processed" / "pdf_failures.json"  # يحدد مسار تقرير ملفات (PDF) اللي ما اتقرتش
    annex_pages_dir: Path = BASE_DIR / "data" / "processed" / "annex_pages"  # يحدد مسار حفظ سطور وجداول ملفات الملاحق علشان ما تتقريش تاني
    image_annexes_path: Path = BASE_DIR / "data" / "processed" / "image_annexes.json"  # يحدد مسار قايمة الملاحق الصور
    annex_number_fixes_path: Path = BASE_DIR / "data" / "processed" / "annex_number_fixes.json"  # يحدد مسار قايمة الأرقام المقسومة اللي اتلزقت في الملاحق
    max_chunk_tokens: int = 512  # يحدد الحد الأقصى لحجم الـ (chunk) بالـ (tokens) (قرار محمد)
    max_overlap_tokens: int = 76  # يحدد الحد الأقصى للـ (overlap) بالـ (tokens) بين أجزاء المادة الواحدة (15% من 512)
    chunks_data_dir: Path = BASE_DIR / "data" / "processed" / "chunks"  # يحدد مسار حفظ ملفات الـ (chunks) بصيغة (jsonl)
    index_dir: Path = BASE_DIR / "data" / "index"  # يحدد مسار حفظ فهرس (Qdrant) المحلي
    collection_name: str = "sanad_laws"  # يحدد اسم الـ (collection) جوه (Qdrant)
    embedding_batch_size: int = 4  # يحدد عدد النصوص اللي بتتحول لـ (vectors) في المرة الواحدة
    embedding_half_precision: bool = True  # يحدد دقة الموديل (fp16) للفهرس والأسئلة (اتقاس بـ scripts/compare_precision.py)
    search_top_k: int = 5  # يحدد عدد النتايج اللي البحث بيرجعها
    search_candidates: int = 30  # يحدد عدد الأجزاء اللي البحث بالمعنى بيجيبها قبل تجميعها في مواد
    use_meaning_search: bool = True  # يشغّل البحث بالمعنى
    use_word_search: bool = True  # يشغّل البحث بالكلمة (BM25) ويتدمج مع المعنى
    rrf_k: int = 60  # يحدد الثابت (k) في دمج الترتيبين (RRF)
    rerank_top_n: int = 10  # يحدد عدد المواد اللي الـ (reranker) بيعيد ترتيبها، وصفر يعني مقفول
    reranker_half_precision: bool = True  # يحدد دقة الـ (reranker) (fp16)
    reranker_max_length: int = 640  # يحدد أقصى طول بالـ (tokens) للسؤال والجزء مع بعض
    reranker_batch_size: int = 4  # يحدد عدد الأزواج اللي الـ (reranker) بيقيّمها في المرة الواحدة
    use_direct_lookup: bool = True  # يشغّل الوصول المباشر للمادة برقمها واسم القانون
    largest_article_tokens: int = 1500  # المادة اللي أكبر من كده بالـ (tokens) ما بتتبعتش للكاتب كلها


# دالة تنشئ وترجع نسخة جاهزة من إعدادات المشروع (Settings)
def get_settings() -> Settings:  # تعرّف دالة (get_settings) وترجع كائناً من نوع (Settings)
    return Settings()  # تنشئ نسخة جديدة من (Settings) وتعيدها للمستدعي
