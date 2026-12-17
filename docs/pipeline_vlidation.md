<div dir="rtl" style="text-align: right;">

# گزارش شناخت داده، اعتبارسنجی، Idempotency، DLQ و ILM

## ۱. بررسی فایل‌های خام (`scripts/inspect_logs.py`)

هر ۴ فایل ورودی متعلق به سرویس `MSSE.BaseModule` (نسخه `28.0.4.0`) در بازه زمانی `2023-11-01T00:00:06.134677+03:30` تا `2023-11-04T14:40:16.008756+03:30` هستند:

| فایل | تعداد رکورد | UTF-8 BOM | CRLF | خطای JSON اولیه |
| :--- | :---: | :---: | :---: | :---: |
| `20231101.json` | 5,778 | بله | بله | 0 |
| `20231102.json` | 5,779 | بله | بله | 0 |
| `20231103.json` | 5,779 | بله | بله | 0 |
| `20231104.json` | 3,532 | بله | بله | 0 |
| **جمع کل** | **20,868** | — | — | **0** |

- **شناسه‌های یکتا در فایل‌های خام:** `20,868` (بدون شناسه تکراری یا گمشده).
- **مقادیر خام `log_type`:** `'statisticsPartial '` (`20,864` بار با فاصله انتهایی) و `'event'` (`4` بار).
- **ساختار `details`:** ۴۲ فیلد شناسایی و در `app-logs-template` به‌صورت صریح نگاشت شدند (شامل اعداد ۶۴ بیتی `long` برای مقادیر حافظه مانند `memoryProcVirtual`).

---

## ۲. تطبیق داده‌های ورودی با Elasticsearch (`scripts/validate_and_analyze.py`)

پس از اعمال `k8s/03b-es-template-job.yaml` و `k8s/02-logstash-configmap.yaml` و ورود کامل هر ۴ فایل، شواهد خام در `evidence/validation_and_analysis.json` ذخیره شد:

| شاخص اعتبارسنجی | مقدار در فایل‌های خام | مقدار در Elasticsearch | وضعیت |
| :--- | :---: | :---: | :---: |
| **تعداد کل رکوردهای معتبر** | 20,868 | 20,868 | ✅ منطبق |
| **تعداد رکوردهای ناموفق (DLQ)** | 0 | 0 | ✅ منطبق |
| **`Performance.Metric.StatisticsPartial`** | 20,788 | 20,788 | ✅ منطبق |
| **`Performance.GC.StatisticsPartial`** | 76 | 76 | ✅ منطبق |
| **`log.rotation.Event`** | 4 | 4 | ✅ منطبق |
| **`log_type: "statisticsPartial"` (پس از `strip`)** | 20,864 | 20,864 | ✅ منطبق |
| **`log_type: "event"`** | 4 | 4 | ✅ منطبق |

### توضیح دو نکته فنی در خروجی اعتبارسنجی

1. **علت عدد `20,866` در `cardinality` فیلد `id`:** تجمیع `cardinality` در Elasticsearch بر پایه الگوریتم تقریبی **HyperLogLog++** کار می‌کند و حتی با `precision_threshold: 40000` دارای خطای تقریب جزئی (~۰.۰۱٪) است. به دلیل تنظیم `document_id => "%{id}"` و وجود `20,868` شناسه یکتا در فایل‌های خام، یکتایی دقیق تمام اسناد تضمین شده است.
2. **نمایش نام فایل تستی در `source_file` حین تست‌های Idempotency:** هنگام بازپردازش یک فایل با نام متفاوت (مثلاً `20231107.json`)، اسناد با همان `_id` بازنویسی (Upsert) می‌شوند و صرفاً متادیتای `source_file` آن‌ها به نام آخرین فایل پردازش‌شده تغییر می‌یابد، بدون اینکه تعداد کل اسناد افزایش یابد.

### توزیع اسناد در ایندکس‌های روزانه (بر مبنای UTC)

| نام ایندکس | وضعیت | `pri` / `rep` | `docs.count` |
| :--- | :---: | :---: | :---: |
| `app-logs-2023.10.31` | `green` | `1` / `0` | 846 |
| `app-logs-2023.11.01` | `green` | `1` / `0` | 5,777 |
| `app-logs-2023.11.02` | `green` | `1` / `0` | 5,778 |
| `app-logs-2023.11.03` | `green` | `1` / `0` | 5,778 |
| `app-logs-2023.11.04` | `green` | `1` / `0` | 2,689 |
| **مجموع** | — | — | **20,868** |

### بررسی نمونه‌ای صحت مقادیر (برای هر ۳ نوع لاگ)

- **نمونه `log.rotation.Event` (دارای BOM در ابتدای `20231101.json`):** شناسه `b4116a78-23fb-4435-98ad-1b8204fad3a7` در `2023-11-01T00:00:06.159358+03:30` بدون خطای BOM ذخیره شد.
- **نمونه `Performance.GC.StatisticsPartial`:** شناسه `a4160b96-348f-4d85-947e-9ea4c2f28abf` در `2023-11-01T00:10:57.912340+03:30` با فیلدهای `details.reason`، `generation`، `gen0Size` تا `LOHSize` به‌درستی پارس و ذخیره شد.
- **نمونه `Performance.Metric.StatisticsPartial`:** شناسه `ccccdff4-3616-43f1-94f4-b57d93b07aba` در `app-logs-2023.11.01` با `_id == id`، تبدیل دقیق `timestamp` (`+03:30`) به `@timestamp` (UTC)، `log_type: "statisticsPartial"` و مقادیر عددی دقیق `details.*` تایید شد.

---

## ۳. اعتبارسنجی Idempotency و جلوگیری از تکرار (هر ۴ سناریو — گام ۷)

تست روی فایل `20231104.json` (شامل ۳,۵۳۲ رکورد که در دو ایندکس UTC `app-logs-2023.11.03` و `app-logs-2023.11.04` قرار می‌گیرند) و همچنین فایل `20231102.json` انجام شد:

| سناریو | عملیات انجام‌شده | کل اسناد (`app-logs-*`) | `Unique IDs (HLL)` | `docs.deleted` روی `11.03` / `11.04` | نتیجه |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **۱. پردازش اولیه** | وضعیت پایه پس از ورود هر ۴ فایل اصلی | **20,868** | 20,866 | `0` / `0` | ✅ Pass |
| **۲. ورود مجدد همان فایل** | انتقال اتمیک مجدد `20231104.json` به `processing/` | **20,868** | 20,866 | `813` / `0` | ✅ Pass |
| **۳. ورود با نام متفاوت** | ورود `20231104_dup.json` (و پیش‌تر `20231107.json`) | **20,868** | 20,866 | `1531` / `2689` | ✅ Pass |
| **۴. Restart لاگ‌استش + ورود مجدد** | ری‌استارت پود Logstash و ورود مجدد `20231104.json` | **20,868** | 20,866 | `1061` / `0` | ✅ Pass |

- **تحلیل رفتار `docs.deleted`:** افزایش دقیق `docs.deleted` (از جمله `2689` روی `app-logs-2023.11.04` برابر با تک‌تک اسناد آن ایندکس) ثابت می‌کند Logstash فایل را واقعاً دوباره خوانده و Elasticsearch اسناد را روی همان `_id` بازنویسی (Upsert) کرده است. کاهش مجدد `docs.deleted` به `0` در دقایق بعد ناشی از فرآیند پس‌زمینه **Lucene Segment Merge** است.

---

## ۴. اعتبارسنجی مدیریت خطا و DLQ (هر ۶ نوع خطا — گام ۸)

فایل آزمایشی `dlq_v2_test.json` شامل هر ۶ نوع خطای ساختاری و نوع داده به `data/processing/` منتقل شد. هر ۶ رکورد بدون توقف پایپ‌لاین و بدون تغییر در تعداد `20,868` سند معتبر در `logs-dlq-2026.12.17` ثبت شدند:

| # | نوع خطا (Task) | مقدار `dlq_reason` ثبت‌شده | لایه تشخیص | ذخیره `message` خام و جزئیات خطا |
| :-: | :--- | :--- | :--- | :--- |
| ۱ | **Invalid JSON** | `invalid_json` | فیلتر Logstash (`_jsonparsefailure`) | ✅ متن شکسته JSON ذخیره شد |
| ۲ | **Missing Required Field** | `missing_id` | فیلتر Logstash | ✅ متن رکورد بدون `id` ذخیره شد |
| ۳ | **Invalid Timestamp** | `invalid_timestamp` | فیلتر Logstash (`_dateparsefailure`) | ✅ رکورد با `timestamp: "not-a-valid-timestamp"` ذخیره شد |
| ۴ | **Unexpected Field Type** | `unexpected_field_type` | Elasticsearch (`HTTP 400`) → DLQ داخلی Logstash (`128mb`) | ✅ متن سند + `es_error_reason` (`document_parsing_exception` روی `details.cpuCoreCount`) ثبت شد |
| ۵ | **Unknown Log Type** | `unknown_log_type` | فیلتر Logstash (سیاست Quarantine) | ✅ رکورد با `process_tag: "Some.Unknown.Tag"` ذخیره شد |
| ۶ | **Truncated Record** | `truncated_record` | فیلتر Logstash (`_jsonparsefailure` بدون `}` پایانی) | ✅ رکورد ناقص `test-truncated-1` ذخیره شد |

پس از ذخیره شواهد، فایل‌های تستی و ایندکس موقت `logs-dlq-2026.12.17` پاکسازی شدند تا محیط زنده عاری از داده آزمایشی باقی بماند.

---

## ۵. اعتبارسنجی ILM و Retention سی‌روزه (گام ۹)

پس از اعمال `k8s/03c-es-ilm-job.yaml` و اتصال `index.lifecycle.name: "app-logs-retention-policy"` به ایندکس‌های فعلی و قالب‌های آینده (`03b-es-template-job.yaml`)، خروجی `GET /app-logs-*/_ilm/explain` برای هر ۵ ایندکس بررسی شد:

| نام ایندکس | `managed` | سیاست فعال (`policy`) | فاز و وضعیت (`phase` / `step`) | عمر ایندکس (`age`) |
| :--- | :---: | :--- | :---: | :---: |
| `app-logs-2023.10.31` | `true` | `app-logs-retention-policy` | `hot` / `complete` | `10.15h` |
| `app-logs-2023.11.01` | `true` | `app-logs-retention-policy` | `hot` / `complete` | `10.15h` |
| `app-logs-2023.11.02` | `true` | `app-logs-retention-policy` | `hot` / `complete` | `10.06h` |
| `app-logs-2023.11.03` | `true` | `app-logs-retention-policy` | `hot` / `complete` | `10.06h` |
| `app-logs-2023.11.04` | `true` | `app-logs-retention-policy` | `hot` / `complete` | `10.06h` |

- هیچ خطای `failed_step` وجود ندارد و محاسبه `age` بر مبنای `index_creation_date_millis` (دسامبر ۲۰۲۶) تضمین می‌کند داده‌های تاریخی نوامبر ۲۰۲۳ تا ۳۰ روز آینده حذف نمی‌شوند.
- همچنین سیاست `app-logs-rollover-policy` (`max_primary_shard_size: 25gb`, `max_age: 7d`, `delete: 30d`) به‌عنوان الگوی Production در کلاستر ثبت شده است.

---

## ۶. مشکلات واقعی کشف و رفع‌شده حین پیاده‌سازی و تست

1. **نصف شدن رکورد در `auto_flush_interval => 2`:** باعث ثبت `5,777` سند به جای `5,778` در تست اول شد؛ با افزایش به `10` ثانیه و انتقال اتمیک فایل‌ها (`.tmp` → `mv`) برطرف شد.
2. **تداخل Data Stream پیش‌فرض `logs-*-*` در Elasticsearch 8:** باعث خطای `HTTP 400` هنگام نوشتن در `logs-dlq-*` شد؛ با تعریف `logs-dlq-template` با اولویت `200` و `replicas: 0` رفع شد.
3. **حذف رکورد `invalid_timestamp` در ایندکس DLQ به‌خاطر Dynamic Date Detection:** در تست اولیه ۶ خطا، فقط ۵ خطا در DLQ ثبت شد؛ زیرا رکورد `missing_id` پیش از `invalid_timestamp` وارد شد و Elasticsearch فیلد `timestamp` را به صورت پویا از نوع `date` تعریف کرد که باعث رد شدن رشته `"not-a-valid-timestamp"` با خطای `400` شد. با افزودن **`"dynamic": false`** و تعریف صریح `timestamp` به‌عنوان `keyword` در `logs-dlq-template`، هر ۶ خطا بدون هیچ `_ignored` ثبت شدند.
4. **قفل شدن PVC هنگام `kubectl rollout restart` در Logstash:** در استراتژی پیش‌فرض `RollingUpdate`، پود جدید پیش از توقف پود قدیمی روی فایل `.lock` مسیر Persistent Queue گیر می‌کرد؛ استفاده از `strategy.type: Recreate` (یا حذف پود فعلی قبل از ساخت پود جدید) برای Deployment تک‌رپلیکا این مشکل را برطرف می‌کند.
5. **ثابت ماندن `inode` در `sincedb`:** حذف و بازنویسی درجا یا ویرایش همان فایل باعث عدم بازخوانی توسط Logstash می‌شد؛ استفاده از کپی به `.tmp` و `mv` برای ایجاد `inode` جدید در تست‌های Idempotency و DLQ رفتار قطعی ایجاد کرد.

</div>