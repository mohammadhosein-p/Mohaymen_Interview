<div dir="rtl" style="text-align: right;">

# مستندات فنی داشبورد پایش عملیاتی (Kibana Operational Observability Dashboard)

این سند مشخصات داشبورد یکپارچه **`MSSE.BaseModule — Operational Observability`** (خروجی قابل ایمپورت در `kibana/dashboards.ndjson`) را تشریح می‌کند که به‌صورت هم‌زمان تمام **۸ نمودار پایه (گام ۵)** و **۱۱ نمودار عملیاتی (گام ۱۰)** را در قالب **۱۴ پنل سازمان‌یافته** پوشش می‌دهد.

---

## ۱. تنظیمات پایه، فیلترها و نحوه ایمپورت

- **مسیر فایل اکسپورت:** `kibana/dashboards.ndjson` (اکسپورت‌شده همراه با Related Objects شامل Data View `app-logs` و فیلد محاسباتی).
- **بازه زمانی ذخیره‌شده (Store time with dashboard):** `2023-11-01 00:00:00` تا `2023-11-04 15:00:00` (با Timezone تنظیم‌شده روی **`Asia/Tehran`** در Advanced Settings برای انطباق دقیق با ساعت‌های گزارش تحلیل رخداد).
- **کنترل تعاملی بالای داشبورد:** فیلتر `Options list` روی فیلد **`process_tag`** جهت فیلتر آنی بین لاگ‌های Metric، GC و Rotation.
- **جداسازی دقیق داده‌ها در پنل‌ها:** روی پنل‌های CPU، Memory و Thread فیلتر KQL برابر `process_tag : "Performance.Metric.StatisticsPartial"` و روی پنل‌های GC فیلتر `process_tag : "Performance.GC.StatisticsPartial"` اعمال شده تا رکوردهای فاقد آن فیلدها، تجمیع‌ها را مخدوش نکنند.

---

## ۲. جدول کامل ۱۴ پنل داشبورد (واحد، Aggregation، بازه و کاربرد)

| # | نام پنل | ردیف | نوع نمودار | محور X / دسته‌بندی | محور Y / محاسبه (Aggregation) | واحد / فرمت | کاربرد عملیاتی |
| :-: | :--- | :-: | :--- | :--- | :--- | :--- | :--- |
| ۱ | **Total Log Count** | ۱ | Metric | کل بازه | `Count` (`20,868`) | تعداد سند | وضعیت کلی / Validation |
| ۲ | **Log Distribution by Process Tag** | ۱ | Pie / Donut | `process_tag` (Top values) | `Count` | تعداد و درصد | Incident و سلامت داده |
| ۳ | **Log Volume Over Time** | ۱ | Bar vertical stacked | `@timestamp` (بازه `1h`) | `Count` — Breakdown by `process_tag` | سند بر ساعت | **بررسی Incident** (تشخیص Gap و توقف لاگ) |
| ۴ | **System CPU Utilization (Avg, Max, P95)** | ۲ | Line | `@timestamp` (بازه `30m`) | `Average`، `Maximum` و `Percentile (95)` روی `details.cpuSysTotal` | درصد (`0.00'%'`) | **بررسی Incident** (پیک ۳۲.۶۸٪ ساعت ۱۴ روز ۴) و ظرفیت |
| ۵ | **Process CPU Utilization (Avg, Max, P95)** | ۲ | Line | `@timestamp` (بازه `30m`) | `Average`، `Maximum` و `Percentile (95)` روی `details.cpuProcTotal` | درصد (`0.00'%'`) | **بررسی Incident** (بار خود سرویس و پیک نیمه‌شب) |
| ۶ | **CPU Process vs. CPU System** | ۲ | Line (دو محوره) | `@timestamp` (بازه `30m`) | محور چپ: `Avg(details.cpuSysTotal)` — محور راست: `Avg(details.cpuProcTotal)` | درصد (`0.00'%'`) | **بررسی Incident** (تفکیک منشأ فشار: کل هاست در برابر سرویس) |
| ۷ | **System Memory Utilization Trend** | ۳ | Area / Line | `@timestamp` (بازه `1h`) | `Average` و `Maximum` روی `details.memorySysUsePer` | درصد (`0.00'%'`) | **روند بلندمدت** (ظرفیت رم سرور) |
| ۸ | **Process Memory: Working Set vs. Private** | ۳ | Line | `@timestamp` (بازه `1h`) | `Average` روی `memoryProcWorkingSet`، `memoryProcPrivate` و `memoryProcGCTotal` | `Bytes (1024)` (نمایش MB) | **روند بلندمدت** (پایش رشد خطی ~5 MB/day در Private Memory) |
| ۹ | **Available Worker Threads** | ۳ | Line | `@timestamp` (بازه `30m`) | `Minimum` روی `details.threadFreeWorker` (محور عمودی `Fit to data`) | تعداد Thread | **بررسی Incident** (تشخیص Thread Pool Starvation) |
| ۱۰ | **GC Events Over Time (Event Rate)** | ۴ | Bar vertical | `@timestamp` (بازه `1h`) | `Count` | رویداد بر ساعت | **Incident و روند بلندمدت** |
| ۱۱ | **GC Distribution by Generation** | ۴ | Pie / Donut | `details.generation` (Top values) | `Count` (`Gen 0: 68`, `Gen 1: 8`) | تعداد رویداد | **روند بلندمدت** (پایش عدم وقوع Gen 2 GC) |
| ۱۲ | **Top GC Reasons** | ۴ | Bar horizontal | `details.reason` (Top values) | `Count` (`InducedNotForced: 76`) | تعداد رویداد | **بررسی Incident** (تشخیص GC اجباری یا فشار حافظه) |
| ۱۳ | **Ingestion Delay (Live Formula)** | ۵ | Metric | کل بازه | `Average` روی Runtime Field `ingestion_delay_seconds` | `Duration` (ثانیه/روز) | **بررسی Incident** (در محیط Live تأخیر ورود داده؛ اینجا اختلاف تاریخی) |
| ۱۴ | **Batch Ingestion Window by Source File** | ۵ | Table | Rows: `source_file` | `Count`، `Min(ingested_at)` و `Max(ingested_at)` | تعداد و Timestamp | **سلامت پایپ‌لاین** (سرعت پردازش ۱۳.۱ تا ۲۶.۵ ثانیه‌ای هر فایل) |

---

## ۳. تصمیمات طراحی نمودارها و محاسبه `Data Ingestion Delay`

### الف) تعریف Runtime Field برای `Data Ingestion Delay` و اثر تاریخی بودن داده‌ها
روی Data View `app-logs` یک فیلد محاسباتی از نوع `Double` به نام `ingestion_delay_seconds` با اسکریپت Painless زیر تعریف شده است:

```painless
if (doc['ingested_at'].size() > 0 && doc['@timestamp'].size() > 0) {
  long diffMs = doc['ingested_at'].value.toInstant().toEpochMilli() - doc['@timestamp'].value.toInstant().toEpochMilli();
  emit(diffMs / 1000.0);
}
```

- **تفسیر عملیاتی:** در یک سیستم زنده (Live)، این فرمول دقیقاً فاصله تولید لاگ تا ایندکس شدن آن را بر حسب ثانیه نشان می‌دهد و افزایش ناگهانی آن نشانه Backpressure یا کندی پایپ‌لاین است.
- **لحاظ کردن تاریخی بودن داده‌ها:** از آنجا که داده‌های پروژه متعلق به نوامبر ۲۰۲۳ هستند و در دسامبر ۲۰۲۶ وارد سیستم شده‌اند، پنل ۱۳ اختلاف تاریخی (~۱۱۴۲ روز) را نمایش می‌دهد. برای اثبات سلامت و سرعت واقعی پایپ‌لاین در محیط تاریخی، **پنل ۱۴ (Batch Ingestion Window)** در کنار آن قرار داده شده است که بازه دقیق `Min` تا `Max` فیلد `ingested_at` را برای هر فایل (~۱۳ تا ۲۷ ثانیه برای ۵,۷۷۸ رکورد) مستند می‌کند.

### ب) نکات دقیق مقیاس و فرمت نمایش در Kibana 8.17
- **فرمت درصد (`0.00'%'`):** مقادیر CPU و درصد حافظه در لاگ‌های خام از قبل در مقیاس `0–100` ذخیره شده‌اند؛ استفاده از فرمت آماده `Percent` در Kibana باعث ضرب شدن در ۱۰۰ می‌شد، بنابراین فرمت `Custom` با الگوی `0.00'%'` اعمال شده است.
- **نمودار دو محوره (پنل ۶):** بیشینه `cpuSysTotal` برابر `32.68%` و بیشینه `cpuProcTotal` تنها `0.23%` است؛ قرار دادن سری Process CPU روی محور راست باعث می‌شود هم‌زمانی یا عدم هم‌زمانی پیک‌های سرویس با کل سیستم به‌وضوح قابل تشخیص باشد.
- **مقیاس محور Threadها (پنل ۹):** به دلیل نوسان بسیار محدود `threadFreeWorker` بین `9,991` تا `9,995`، گزینه `Bounds: Fit to data` فعال شده تا تغییرات جزئی روی نمودار خوانا بمانند.

---

## ۴. تفکیک نمودارهای مناسب بررسی Incident در برابر روند بلندمدت (Capacity Planning)

| هدف تحلیل | پنل‌های اصلی داشبورد | چه چیزی را پاسخ می‌دهند؟ |
| :--- | :--- | :--- |
| **بررسی سریع Incident (عیب‌یابی لحظه‌ای)** | پنل‌های **۳، ۴، ۵، ۶، ۹، ۱۲، ۱۳ و ۱۴** | آیا دریافت لاگ متوقف شده یا Gap دارد؟ آیا پیک CPU از خود سرویس است یا سیستم‌عامل؟ آیا Thread Pool دچار Starvation شده؟ آیا GC اجباری رخ داده و پایپ‌لاین تأخیر دارد؟ |
| **تحلیل روند بلندمدت و ظرفیت (Capacity & Leak)** | پنل‌های **۷، ۸، ۱۰ و ۱۱** | آیا حافظه سرور یا Private Memory سرویس طی چند روز روند صعودی خطی دارد؟ آیا نرخ GC پایدار است و آیا Gen 2 GC برای تخلیه LOH اجرا می‌شود؟ |

</div>