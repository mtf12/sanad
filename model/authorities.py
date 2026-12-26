# The fixed list of competent authorities and the choice of one for a question.

from retrieval.bm25_search import tokenize

# The day every link below was opened.
CHECKED_DATE = "2026-12-26"
AUTHORITIES = [
    {
        "name_ar": "الهيئة الاتحادية للموارد البشرية الحكومية",
        "name_en": "Federal Authority for Government Human Resources",
        "link": "https://www.fahr.gov.ae/en/home",
        "topics": ["موظف حكومي", "موظف اتحادي", "حكومة اتحادية", "موارد بشرية حكومية", "federal employee",
                   "government employee"],
    },
    {
        "name_ar": "وزارة الموارد البشرية والتوطين",
        "name_en": "Ministry of Human Resources and Emiratisation",
        "link": "https://mohre.gov.ae/ar",
        "topics": ["قانون العمل", "علاقات العمل", "عقد العمل", "صاحب العمل", "ساعات العمل", "إصابة عمل", "تصريح عمل",
                   "عمال", "راتب", "أجر العامل", "توطين", "عمالة منزلية", "labour", "labor", "salary", "employer",
                   "worker"],
    },
    {
        "name_ar": "الهيئة الاتحادية للهوية والجنسية والجمارك وأمن المنافذ",
        "name_en": "Federal Authority for Identity, Citizenship, Customs and Port Security",
        "link": "https://icp.gov.ae/",
        "topics": ["تصريح الإقامة", "الإقامة الذهبية", "تأشيرة الإقامة", "تجديد الإقامة", "أجدد الإقامة", "بطاقة الهوية", "الهوية الإماراتية",
                   "تأشيرة", "الجنسية الإماراتية", "اكتساب الجنسية", "سحب الجنسية", "جواز السفر", "جمارك",
                   "المنافذ الحدودية", "residency", "visa", "emirates id",
                   "passport", "nationality", "customs"],
    },
    {
        "name_ar": "وزارة الداخلية",
        "name_en": "Ministry of Interior",
        "link": "https://moi.gov.ae/",
        "topics": ["قانون المرور", "السير والمرور", "مخالفة مرورية", "إشارة المرور", "رخصة القيادة", "مركبة", "شرطة", "دفاع مدني", "أسلحة", "traffic", "driving licence",
                   "police", "civil defence"],
    },
    {
        "name_ar": "الهيئة الاتحادية للضرائب",
        "name_en": "Federal Tax Authority",
        "link": "https://tax.gov.ae/ar/default.aspx",
        "topics": ["ضريبة", "ضرائب", "القيمة المضافة", "انتقائية", "tax", "vat", "excise"],
    },
    {
        "name_ar": "وزارة العدل",
        "name_en": "Ministry of Justice",
        "link": "https://moj.gov.ae/",
        "topics": ["محكمة", "السلطة القضائية", "القضاء الاتحادي", "دعوى", "محام", "محاماة", "كاتب العدل", "تحكيم", "court", "lawsuit", "lawyer",
                   "notary"],
    },
    {
        "name_ar": "هيئة تنظيم الاتصالات والحكومة الرقمية",
        "name_en": "Telecommunications and Digital Government Regulatory Authority",
        "link": "https://tdra.gov.ae/ar/",
        "topics": ["اتصالات", "إنترنت", "موقع إلكتروني", "حكومة رقمية", "telecom", "telecommunications", "internet"],
    },
    {
        "name_ar": "وزارة التربية والتعليم",
        "name_en": "Ministry of Education",
        "link": "https://moe.gov.ae/",
        "topics": ["تعليم", "مدرسة", "طالب جامعي", "طلبة", "معلم", "جامعة", "education", "school", "student",
                   "university"],
    },
]


# Count the topics of an authority that appear in the words of the question.
def count_topic_matches(words: list[str], topics: list[str]) -> int:
    text = f" {' '.join(words)} "
    return sum(f" {' '.join(tokenize(topic))} " in text for topic in topics)


# Pick the authority whose topic words the question holds most, or None.
def pick_authority(question: str) -> dict | None:
    words = tokenize(question.lower())
    best = max(AUTHORITIES, key=lambda authority: count_topic_matches(words, authority["topics"]))
    return best if count_topic_matches(words, best["topics"]) else None
