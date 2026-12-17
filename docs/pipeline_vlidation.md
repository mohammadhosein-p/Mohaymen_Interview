<div dir="rtl" style="text-align: right;">

# گزارش شناخت داده و اعتبارسنجی پایپ‌لاین (Data Validation)

## ۱. بررسی فایل‌های خام (`scripts/inspect_logs.py`)

هر ۴ فایل ورودی متعلق به سرویس `MSSE.BaseModule` (نسخه `28.0.4.0`) در بازه زمانی `2023-11-01T00:00:06.134677+03:30` تا `2023-11-04T14:40:16.008756+03:30` هستند:

| فایل | تعداد رکورد | UTF-8 BOM | CRLF | خطای JSON اولیه |
| :--- | :---: | :---: | :---: | :---: |
| `20231101.json` | 5,778 | بله | بله | 0 |
| `20231102.json` | 5,779 | بله | بله | 0 |
| `20231103.json` | 5,779 | بله | بله | 0 |
| `20231104.json` | 3,532 | بله | بله | 0 |
| **جمع کل** | **20,868** | — | — | **0** |

* **شناسه‌های یکتا در فایل‌های خام:** `20,868` (بدون شناسه تکراری یا گمشده).
* **مقادیر خام `log_type`:** `'statisticsPartial '` (`20,864` بار با فاصله انتهایی) و `'event'` (`4` بار).
* **ساختار `details`:** ۴۲ فیلد شناسایی و در `app-logs-template` به‌صورت صریح نگاشت شدند (شامل اعداد ۶۴ بیتی `long` برای مقادیر حافظه مانند `memoryProcVirtual`).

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

1. **چرا `cardinality` روی فیلد `id` عدد `20,866` (۲ عدد کمتر از `20,868`) برگرداند؟**
   تجمیع `cardinality` در Elasticsearch بر پایه الگوریتم تقریبی **HyperLogLog++** کار می‌کند و حتی با `precision_threshold: 40000` دارای خطای تقریب بسیار ناچیز (~۰.۰۱٪) است. از آنجا که در خروجی Logstash مقدار `_id` هر سند دقیقاً برابر `id` ست شده و در فایل‌های خام نیز `0` شناسه تکراری وجود داشته است، یکتایی دقیق هر `20,868` سند تضمین شده است.
2. **چرا در تفکیک `source_file` نام `20231107.json` به جای `20231102.json` دیده می‌شود؟**
   در حین اجرای **تست Idempotency (سناریوی ۳)**، فایل `20231102.json` با نام جدید `20231107.json` مجدداً وارد پایپ‌لاین شد. Logstash هر `5,779` رکورد آن را با همان `_id`های قبلی بازنویسی (Upsert) کرد؛ در نتیجه هیچ سند تکراری ساخته نشد و صرفاً متادیتای `source_file` آن رکوردها به نام فایل دوم تغییر یافت.

### توزیع اسناد در ایندکس‌های روزانه (بر مبنای UTC)

| نام ایندکس | وضعیت | `docs.count` |
| :--- | :---: | :---: |
| `app-logs-2023.10.31` | `green` | 846 |
| `app-logs-2023.11.01` | `green` | 5,777 |
| `app-logs-2023.11.02` | `green` | 5,778 |
| `app-logs-2023.11.03` | `green` | 5,778 |
| `app-logs-2023.11.04` | `green` | 2,689 |
| **مجموع** | — | **20,868** |

### بررسی نمونه‌ای صحت مقادیر (برای هر ۳ نوع لاگ)

* **نمونه `log.rotation.Event` (رکورد اول فایل `20231101.json` دارای BOM):** شناسه `b4116a78-23fb-4435-98ad-1b8204fad3a7` در زمان `2023-11-01T00:00:06.159358+03:30` بدون خطای BOM ذخیره شد.
* **نمونه `Performance.GC.StatisticsPartial`:** شناسه `a4160b96-348f-4d85-947e-9ea4c2f28abf` در زمان `2023-11-01T00:10:57.912340+03:30` با فیلدهای `details.reason`، `generation`، `gen0Size` تا `LOHSize` به‌درستی پارس و ذخیره شد.
* **نمونه `Performance.Metric.StatisticsPartial`:** شناسه `ccccdff4-3616-43f1-94f4-b57d93b07aba` در `app-logs-2023.11.01`:
  * `_id` برابر `id` ثبت شد.
  * `timestamp` خام برابر `2023-11-01T23:59:47.727420+03:30` و `@timestamp` برابر معادل UTC یعنی `2023-11-01T20:29:47.727Z` ذخیره شد.
  * `log_type` پس از `strip` برابر `statisticsPartial` ثبت شد و فیلدهای `details.*` (مثل `cpuSysTotal: 0.677...`, `memoryProcWorkingSet: 405557248`, `threadFreeWorker: 9995`) کاملاً دقیق هستند.

## ۳. تست Idempotency (جلوگیری از تکرار)

* **سناریوی ۱ (پردازش اولیه):** ورود هر ۴ فایل با مجموع دقیق `20,868` سند.
* **سناریوی ۳ (همان فایل با نام متفاوت):** فایل `20231102.json` با نام `20231107.json` در `data/processing/` قرار داده شد. ستون `docs.deleted` روی `app-logs-2023.11.01` (`574`) و `app-logs-2023.11.02` (`530`) افزایش یافت (تأیید بازنویسی اسناد)، در حالی که `docs.count` کلی دقیقاً روی **`20,868`** ثابت ماند.

## ۴. تست مدیریت خطا و قرنطینه (DLQ)

یک فایل آزمایشی (`dlq_test.json`) شامل ۳ رکورد عمداً نامعتبر (JSON شکسته، رکورد بدون `id` و `process_tag` ناشناخته) وارد `data/processing/` شد. Logstash بدون توقف، هر ۳ رکورد را با دلیل دقیق به `logs-dlq-2026.12.17` هدایت کرد و تعداد `app-logs-*` روی `20,868` ثابت ماند:

</div>

```json
{
  "hits": {
    "total": { "value": 3, "relation": "eq" },
    "hits": [
      {
        "_index": "logs-dlq-2026.12.17",
        "_source": {
          "source_file": "/data/processing/dlq_test.json",
          "dlq_reason": "unknown_log_type"
        }
      },
      {
        "_index": "logs-dlq-2026.12.17",
        "_source": {
          "dlq_reason": "invalid_json",
          "source_file": "/data/processing/dlq_test.json"
        }
      },
      {
        "_index": "logs-dlq-2026.12.17",
        "_source": {
          "source_file": "/data/processing/dlq_test.json",
          "dlq_reason": "missing_id"
        }
      }
    ]
  }
}
```

<div dir="rtl" style="text-align: right;">

پس از تأیید، فایل تستی و ایندکس موقت `logs-dlq-2026.12.17` پاکسازی شدند (`{"acknowledged":true}`).

## ۵. مشکلات کشف و رفع‌شده حین تست

1. **نصف شدن یک رکورد در اجرای اول (`deb6d79b-49bf-4e2e-9c8f-f0acc7f60063`):** با `auto_flush_interval => 2` تعداد `app-logs-*` برابر `5,777` شد و Logstash ورودی `5,779` ثبت کرد. پس از افزایش `auto_flush_interval` به `10` ثانیه و انتقال اتمیک فایل‌ها با `.tmp`، آمار دقیق `in/filtered/out: 5778` و `count: 5778` به دست آمد.
2. **خطای HTTP 400 هنگام نوشتن در `logs-dlq-*`:** قالب پیش‌فرض `logs-*-*` در Elasticsearch 8 ایندکس را به Data Stream (`.ds-logs-dlq-...`) با `replicas: 1` تبدیل کرده بود. با تعریف `logs-dlq-template` با اولویت `200` و `replicas: 0` در `k8s/03b-es-template-job.yaml` برطرف شد.
3. **خطای حذف با Wildcard و کش شدن `sincedb` در RAM:** دستور `DELETE /app-logs-*` در Elasticsearch مسدود است (نیاز به نام دقیق ایندکس‌ها). همچنین حذف `sincedb_logs` پیش از `delete pod` بی‌اثر بود چون Logstash هنگام خاموشی، مقدار داخل RAM را مجدداً روی دیسک می‌نوشت؛ در تست با تغییر `inode` فایل (جایگزینی `.tmp` → `mv`) بازخوانی کامل انجام شد.


</div>
