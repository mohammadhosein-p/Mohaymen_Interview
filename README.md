<div dir="rtl" style="text-align: right;">

# زیرساخت پایش و تحلیل متمرکز لاگ (SRE Log Monitoring)

این مخزن پیاده‌سازی زیرساخت متمرکز جمع‌آوری، پردازش، ذخیره‌سازی، مصورسازی و مدیریت چرخه عمر لاگ‌های عملکردی سرویس `MSSE.BaseModule` با استفاده از استک **ELK 8.17.0** (Logstash، Elasticsearch، Kibana) روی **K3s** و خودکارسازی استقرار با **Ansible** است.

## ساختار مخزن (بخش‌های تکمیل‌شده تا `v0.4-lifecycle`)

```text
log-monitoring/
├── ansible/                           # پلی‌بوک‌ها و رول‌های استقرار K3s و ELK
├── elasticsearch/
│   └── ilm/
│       ├── app-logs-retention-policy.json   # سیاست Retention سی‌روزه (برای ایندکس‌های روزانه)
│       └── app-logs-rollover-policy.json    # سیاست Rollover (25GB/7d) + Retention برای Production
├── k8s/
│   ├── 02-logstash-configmap.yaml     # تنظیمات logstash.yml (PQ + DLQ) و پایپ‌لاین logstash.conf
│   ├── 03b-es-template-job.yaml       # ConfigMap و Job ثبت قالب‌های ES (با اتصال به ILM)
│   ├── 03c-es-ilm-job.yaml            # ConfigMap و Job ثبت سیاست‌های ILM و اتصال به ایندکس‌ها
│   └── 05-logstash.yaml               # Deployment، Service و PVC مربوط به Logstash
├── kibana/
│   └── dashboards.ndjson              # خروجی قابل ایمپورت داشبورد ۱۴ پنلی + Data View + Runtime Field
├── scripts/
│   ├── inspect_logs.py                # تحلیل ساختار، Encoding و آمار مرجع فایل‌های خام
│   └── validate_and_analyze.py        # اعتبارسنجی ES و استخراج شواهد تحلیل رخداد
├── evidence/
│   └── validation_and_analysis.json   # شواهد خام JSON استخراج‌شده از Elasticsearch
└── docs/
    ├── decisions.md                   # تصمیمات فنی، Trade-offها و پاسخ سؤالات معماری و ILM
    ├── pipeline-validation.md         # گزارش اعتبارسنجی ۲۰,۸۶۸ رکورد، Idempotency، DLQ و ILM
    ├── dashboard.md                   # مستندات فنی داشبورد ۱۴ پنلی، واحدها، Aggregationها و کاربردها
    └── incident-analysis.md           # گزارش تحلیل رفتار سرویس و پاسخ به ۷ سؤال عملیاتی
```

*(بخش‌های مربوط به آرشیو خودکار، Alerting، Self-Monitoring، تست‌های خرابی/کارایی، معماری Production و Runbook در فازهای بعدی اضافه می‌شوند.)*

## پیش‌نیازها و راه‌اندازی

- سرور لینوکسی (یا VM) دارای **K3s** و فضای ذخیره‌سازی کافی برای PVCهای Elasticsearch و Logstash
- **Ansible** روی ماشین اجراکننده
- فایل‌های لاگ ورودی در مسیر جداگانه (فایل‌های اصلی تغییر داده نمی‌شوند)

۱. مقادیر محرمانه (`ELASTIC_PASSWORD`، `LOGSTASH_WRITER_PASSWORD` و سایر متغیرهای موردنیاز) را پیش از اجرا در متغیرهای محیطی یا Secret کوبرنتیز (`elk-secrets` در Namespace `elk`) تنظیم کنید؛ هیچ رمزی در مخزن ذخیره نشده است.

۲. پس از استقرار زیرساخت با Ansible، مانیفست‌های سیاست ILM، قالب‌های Elasticsearch و پایپ‌لاین Logstash به ترتیب زیر اعمال می‌شوند:

```bash
kubectl apply -f k8s/03c-es-ilm-job.yaml
kubectl wait --for=condition=complete job/es-apply-ilm -n elk --timeout=60s

kubectl apply -f k8s/03b-es-template-job.yaml
kubectl wait --for=condition=complete job/es-apply-templates -n elk --timeout=60s

kubectl apply -f k8s/02-logstash-configmap.yaml
kubectl apply -f k8s/05-logstash.yaml
```

*(چون فایل‌های `logstash.yml` و `logstash.conf` با `subPath` مانت شده‌اند و PVC به صورت `ReadWriteOnce` است، پس از تغییر ConfigMap پود Logstash را با `kubectl delete pod -n elk -l app=logstash` مجدداً راه‌اندازی کنید.)*

۳. بررسی سلامت سرویس‌ها، قالب‌ها و ILM:

```bash
kubectl get pods,pvc,jobs -n elk
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_cluster/health?pretty"
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/app-logs-*/_ilm/explain?pretty"
curl -s --noproxy '*' http://127.0.0.1:9600/_node/stats/pipelines | head -c 300
```

## ورود داده و دسترسی به داشبورد Kibana

برای جلوگیری از خوانده شدن فایل نیمه‌کپی‌شده توسط Logstash، فایل‌ها از `data/incoming/` به‌صورت اتمیک (با پسوند موقت `.tmp` و `mv`) به `data/processing/` منتقل می‌شوند:

```bash
cp /opt/log-monitoring/data/incoming/20231101.json /opt/log-monitoring/data/processing/20231101.tmp
mv -f /opt/log-monitoring/data/processing/20231101.tmp /opt/log-monitoring/data/processing/20231101.json
```

برای مشاهده داشبورد و لاگ‌ها بدون باز کردن پورت روی اینترنت، از تونل SSH استفاده کنید:

```bash
ssh -L 5601:127.0.0.1:5601 root@<SERVER_IP>
```

سپس در `http://127.0.0.1:5601` از مسیر **Stack Management → Saved Objects → Import** فایل `kibana/dashboards.ndjson` را ایمپورت کنید. داشبورد `MSSE.BaseModule — Operational Observability` همراه با Data View (`app-logs`)، فیلد محاسباتی `ingestion_delay_seconds` و بازه زمانی ذخیره‌شده (`2023-11-01 00:00:00` تا `2023-11-04 15:00:00` به وقت `Asia/Tehran`) آماده مشاهده است.

## اعتبارسنجی سریع

```bash
ES_PASSWORD="${ELASTIC_PASSWORD}" python3 scripts/validate_and_analyze.py
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_cat/indices/app-logs-*,logs-dlq-*?v&s=index"
```

نتیجه ثبت‌شده: **20,868** رکورد یکتا (`20,788` متریک، `76` رویداد GC و `4` رویداد Rotation) در ۵ ایندکس روزانه (`app-logs-2023.10.31` تا `app-logs-2023.11.04`)، همگی با وضعیت `green` و تحت مدیریت `app-logs-retention-policy`.

## وضعیت پروژه و محدودیت‌های شناخته‌شده

- **تکمیل‌شده (فازهای ۱ تا ۳ — تا گام ۱۰ و گام ۱۹):** زیرساخت K3s + ELK 8.17.0، امنیت پایه (`logstash_writer` و Secretها)، جمع‌آوری و Explicit Mapping ۴۲ فیلد، اعتبارسنجی ۱۰۰٪ داده‌ها، داشبورد یکپارچه ۱۴ پنلی (`dashboards.ndjson`)، اثبات Idempotency در هر ۴ سناریو، مدیریت خطا و DLQ برای هر ۶ نوع خطا (شامل DLQ داخلی Logstash و `"dynamic": false`)، سیاست‌های ILM/Retention/Rollover و گزارش تحلیل رخداد (۷ سؤال).
- **در دست اقدام (فازهای بعدی):** آرشیو خودکار فشرده و دارای متادیتا (گام ۶ و ۱۲)، Alerting و Pipeline Self-Monitoring (گام ۱۱ و ۱۸)، تست‌های Failure Recovery، Backpressure، Chaos و کارایی ۱۰x (گام ۱۴ تا ۱۷)، طراحی معماری Production و Runbook (گام ۲۰ و ۲۱).
- **محدودیت محیط آزمایشی:** ارتباط داخلی بین سرویس‌ها در کلاستر تک‌نود به‌صورت HTTP است (در طراحی Production از TLS کامل استفاده می‌شود).

</div>