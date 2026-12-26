from pathlib import Path  # يستورد كلاس (Path) للتعامل مع مسارات الملفات والمجلدات بشكل آمن عبر الأنظمة
from pydantic import SecretStr  # يستورد نوع (SecretStr) علشان المفتاح ما يتطبعش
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
    gemini_api_key: SecretStr = SecretStr("")  # مفتاح (Gemini) من (.env)، وما يتطبعش ولا يتسجل
    llm_model: str = "gemini-3.8-flash"  # يحدد الموديل الأساسي
    llm_spare_model: str = "gemini-3.5-flash-lite"  # يحدد الموديل الاحتياطي
    llm_timeout_seconds: float = 30  # يحدد أقصى وقت للنداء الواحد بالثواني
    llm_retries: int = 1  # يحدد عدد المحاولات التانية للموديل الأساسي قبل الاحتياطي
    langfuse_public_key: SecretStr = SecretStr("")  # مفتاح (Langfuse) العام من (.env)، ومن غير المفتاحين المراقبة مقفولة
    langfuse_secret_key: SecretStr = SecretStr("")  # مفتاح (Langfuse) السري من (.env)، وما يتطبعش ولا يتسجل
    langfuse_base_url: str = "https://cloud.langfuse.com"  # عنوان (Langfuse)، والافتراضي السحابة في (EU)
    question_max_chars: int = 1000  # يحدد أقصى طول للسؤال بالحروف
    understand_thinking_level: str = "low"  # يحدد مستوى تفكير فهم السؤال
    writer_thinking_level: str = "medium"  # يحدد مستوى تفكير الكاتب
    understand_timeout_seconds: float = 10  # يحدد أقصى وقت لفهم السؤال كله
    answer_deadline_seconds: float = 60  # يحدد أقصى وقت للسؤال البسيط كله
    follow_up_messages: int = 3  # يحدد عدد الرسايل القديمة اللي بتتبعت مع سؤال المتابعة
    follow_up_max_words: int = 4  # السؤال اللي كلماته قد كده أو أقل يتحسب سؤال متابعة
    answer_rewrites: int = 1  # يحدد عدد مرات إعادة الكتابة بعد رفض الفحص
    use_report_team: bool = True  # يبعت الطلب الكبير للفريق، ولو مقفول يروح للكاتب الواحد
    big_request_call_limit: int = 9  # أقصى نداءات للموديل في الطلب الكبير، ومعاها الفهم والمحاولات التانية
    big_request_deadline_seconds: float = 120  # يحدد أقصى وقت للطلب الكبير كله
    research_questions_max: int = 4  # أقصى أسئلة يقسم لها الباحث الطلب
    review_send_backs: int = 2  # أقصى مرات المراجع يرجّع المسودة للكاتب
    database_url: SecretStr = SecretStr("")  # عنوان (PostgreSQL) من (.env)، ولو فاضي المحادثات في الذاكرة وتضيع مع القفل
    load_models: bool = True  # يحمّل الفهرس والموديلات مع بداية السيرفر، وقفله لشغل الصفحات والاختبارات
    cookie_secure: bool = True  # علامة (Secure) على (cookie) الجلسة، وتتقفل بس للتجربة على (http) في (Safari)
    ip_hash_salt: SecretStr = SecretStr("")  # سر (hash) عنوان الـ (IP)، ولو فاضي بيتعمل واحد عشوائي كل تشغيل
    trusted_proxies: list[str] = []  # عناوين الـ (proxy) بتاعنا، ومنها بس بنصدق (X-Forwarded-For)
    session_questions_per_minute: int = 10  # أقصى أسئلة للجلسة في الدقيقة
    ip_questions_per_minute: int = 30  # أقصى أسئلة لعنوان الـ (IP) في الدقيقة
    session_big_requests_per_day: int = 3  # أقصى طلبات كبيرة للجلسة في اليوم
    daily_question_limit: int = 200  # أقصى أسئلة للكل في اليوم، رقم حذر لحد ما نعرف الحد المجاني الحقيقي
    ip_daily_share: float = 0.1  # أقصى نصيب لعنوان (IP) واحد من الحد اليومي
    ask_max_waiting: int = 2  # أقصى أسئلة مستنية ورا السؤال اللي بيتجاوب
    ask_ping_seconds: float = 5  # كل كام ثانية سكوت نبعت (ping)
    max_request_bytes: int = 100_000  # أقصى حجم لجسم الطلب بالبايت


# دالة تنشئ وترجع نسخة جاهزة من إعدادات المشروع (Settings)
def get_settings() -> Settings:  # تعرّف دالة (get_settings) وترجع كائناً من نوع (Settings)
    return Settings()  # تنشئ نسخة جديدة من (Settings) وتعيدها للمستدعي
