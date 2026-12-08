import logging  # يستورد مكتبة (logging) القياسية لتسجيل رسائل التشغيل والأخطاء
import sys  # يستورد مكتبة (sys) للوصول إلى مخرج الطرفية القياسي (stdout)


# دالة تضبط إعدادات الـ (logging) الأساسية للمشروع مرة واحدة بشكل موحد
def setup_logging(level_name: str = "INFO") -> None:  # تعرّف دالة (setup_logging) وتأخذ اسم المستوى افتراضياً (INFO)
    level = getattr(logging, level_name.upper(), logging.INFO)  # تحول اسم المستوى لحروف كبيرة وتجلب قيمته العددية أو ترجع (INFO)
    logging.basicConfig(  # تهيئ الإعدادات الجذرية لنظام الـ (logging)
        level=level,  # تعين الحد الأدنى لمستوى الرسائل التي ستظهر
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",  # تحدد شكل كل سطر سجل (وقت، مستوى، اسم الموديول، رسالة)
        datefmt="%Y-%m-%d %H:%M:%S",  # تحدد صيغة عرض التاريخ والوقت في السجلات
        handlers=[logging.StreamHandler(sys.stdout)],  # توجه مخرجات السجلات إلى (stdout) في الـ (Terminal)
        force=True,  # تجبر النظام على إعادة ضبط الـ (handlers) حتى لو تم استدعاء الدالة مسبقاً
    )  # تغلق استدعاء (logging.basicConfig)
