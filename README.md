<div dir="rtl" style="text-align: right;">

# زیرساخت پایش و تحلیل متمرکز لاگ (SRE Log Monitoring)

این مخزن پیاده‌سازی کامل زیرساخت متمرکز جمع‌آوری، پردازش، ذخیره‌سازی، مصورسازی، هشداردهی، آرشیو خودکار و آزمون پایداری/کارایی لاگ‌های عملکردی سرویس `MSSE.BaseModule` با استفاده از استک **ELK 8.17.0**، **Prometheus + Alertmanager** روی **K3s** و خودکارسازی استقرار با **Ansible** (همراه با پیکربندی `docker-compose.yml` برای اجرای محلی) است.

---

## ساختار فعلی مخزن

```text
log-monitoring/
├── README.md                                  # راهنمای جامع ساختار، استقرار، اجرا و اعتبارسنجی
├── .env.example                               # نمونه متغیرهای محیطی برای Docker Compose
├── .gitignore
├── LICENSE
├── docker-compose.yml                         # اجرای سریع محلی Elasticsearch، Kibana و Logstash
├── commands.txt                               # یادداشت دستورات پرکاربرد عملیاتی
├── notes.txt                                  # یادداشت‌های فنی پروژه
│
├── ansible/                                   # خودکارسازی استقرار K3s و استک ELK
│   ├── ansible.cfg
│   ├── deploy.yml                             # پلی‌بوک اصلی استقرار (xray, k3s, project_sync, elk_prepare, elasticsearch, elk_services)
│   ├── requirements.yml                       # وابستگی‌های Galaxy / Collectionها
│   ├── inventory/
│   │   ├── local.ini                          # اینونتوری اجرای لوکال
│   │   ├── vps.example.ini                    # نمونه اینونتوری سرور ریموت
│   │   └── vps.ini                            # اینونتوری سرور ریموت
│   ├── vars/
│   │   ├── secrets.yml.example                # نمونه فایل رمزها برای Ansible
│   │   └── secrets.yml                        # مقادیر محرمانه استقرار (خارج از کنترل نسخه در محیط واقعی)
│   ├── templates/
│   │   └── env.j2
│   └── roles/
│       ├── xray/                              # رول اختیاری پروکسی برای دریافت ایمیج‌ها در محیط محدود
│       ├── docker/                            # نصب و پیکربندی Docker (غیرفعال به‌صورت پیش‌فرض در deploy.yml)
│       ├── k3s/                               # نصب و آماده‌سازی کلاستر تک‌نود K3s
│       ├── project_sync/                      # همگام‌سازی فایل‌های پروژه روی میزبان هدف
│       ├── elk_prepare/                       # تنظیم sysctl، ساخت پوشه‌های data و اعمال Namespace/Secret/ConfigMap
│       ├── elasticsearch/                     # استقرار و بررسی سلامت Elasticsearch و ساخت کاربر logstash_writer
│       └── elk_services/                      # استقرار Kibana و Logstash و راستی‌آزمایی اتصال و سلامت
│
├── elasticsearch/
│   ├── ilm/
│   │   ├── app-logs-retention-policy.json     # سیاست Retention سی‌روزه برای ایندکس‌های روزانه
│   │   └── app-logs-rollover-policy.json      # سیاست Rollover (25GB / 7d) + Retention برای Production
│   └── templates/
│       ├── app-logs-template.json             # قالب و Explicit Mapping برای ۴۲ فیلد details
│       └── logs-dlq-template.json             # قالب ایندکس Dead Letter Queue (logs-dlq-*)
│
├── logstash/
│   ├── config/
│   │   └── logstash.yml                       # تنظیمات Persistent Queue (512MB) و مانیتورینگ
│   └── pipeline/
│       └── logstash.conf                      # پایپ‌لاین دریافت فایل، multiline، پارس JSON، ولیدیشن و DLQ
│
├── k8s/                                       # مانیفست‌های Kubernetes (K3s) در Namespace elk
│   ├── 00-namespace.yaml                      # تعریف Namespace elk
│   ├── 01-secret.yaml                         # ساختار Secret (elk-secrets)
│   ├── 02-logstash-configmap.yaml             # ConfigMap شامل logstash.yml (PQ + DLQ) و logstash.conf
│   ├── 03-elasticsearch.yaml                  # Deployment، Service و PVC مربوط به Elasticsearch
│   ├── 03b-es-template-job.yaml               # Job ثبت قالب‌های app-logs-template و logs-dlq-template
│   ├── 03c-es-ilm-job.yaml                    # Job ثبت سیاست‌های ILM در Elasticsearch
│   ├── 04-kibana.yaml                         # Deployment و Service مربوط به Kibana
│   ├── 05-logstash.yaml                       # Deployment (با strategy: Recreate)، Service و PVC
│   ├── 06-archive-cronjob.yaml                # CronJob آرشیو خودکار هر ۱۵ دقیقه (راستی‌آزمایی ES + SHA-256)
│   ├── 07-monitoring-exporter.yaml            # Exporter مستقل متریک‌های Prometheus روی پورت 9114
│   └── 08-prometheus-alertmanager.yaml        # Prometheus + Alertmanager + قوانین هشدار عملیاتی
│
├── kibana/
│   └── export.ndjson                          # خروجی داشبورد ۱۴ پنلی + Data View + Runtime Field
│
├── scripts/
│   ├── inspect_logs.py                        # تحلیل ساختار، Encoding (BOM/CRLF) و آمار مرجع فایل‌های خام
│   ├── validate_and_analyze.py                # اعتبارسنجی ES و استخراج شواهد تحلیل رخداد
│   ├── archive_logs.py                        # اسکریپت آرشیو ایمن با راستی‌آزمایی ES، فشرده‌سازی اتمیک و SHA-256
│   ├── elk_exporter.py                        # کد Prometheus Exporter برای متریک‌های زیرساخت و سرویس
│   ├── gen_chaos_log.py                       # تولیدکننده لاگ آزمایشی برای سناریوهای Chaos و DLQ
│   ├── gen_perf_10x.py                        # تولیدکننده دیتاست ۱۰x با ID یکتا (۲۰۸,۶۸۰ رکورد / ~۳۹۰.۵۸ MB)
│   └── run_perf_bench.py                      # بنچمارک خودکار کارایی و ثبت گزارش JSON
│
├── reports/
│   ├── performance_baseline.json              # گزارش بنچمارک ۱۰x با کانفیگ پایه (workers=4, batch_size=125)
│   └── performance_tuned.json                 # گزارش بنچمارک ۱۰x با کانفیگ بهینه (workers=4, batch_size=1000)
│
├── evidence/
│   ├── inspect_logs.txt                       # خروجی متنی بررسی فایل‌های خام ورودی
│   ├── dlq-full-result.json                   # شواهد خام JSON از بررسی DLQ و اسناد نامعتبر
│   ├── alerts/
│   │   └── image.png                          # تصویر شواهد هشدارهای Alertmanager / Prometheus
│   └── kibana-dashboard/
│       ├── kibana-dashboard-screenshot1.png   # اسکرین‌شات بخش اول داشبورد Kibana
│       └── kibana-dashboard-screenshot2.png   # اسکرین‌شات بخش دوم داشبورد Kibana
│
└── docs/
    ├── decisions.md                           # تصمیمات فنی، Trade-offها و پاسخ سؤالات معماری، DLQ و ILM
    ├── pipeline_vlidation.md                  # گزارش اعتبارسنجی ۲۰,۸۶۸ رکورد، Idempotency، DLQ و ILM
    ├── dashboard.md                           # مستندات فنی داشبورد ۱۴ پنلی، واحدها و Aggregationها
    └── code_artifacts.md                      # گزارش تحلیل رفتار سرویس `MSSE.BaseModule` و پاسخ سؤالات عملیاتی
```

---

## پیش‌نیازها و روش‌های راه‌اندازی

### ۱. راه‌اندازی اصلی روی K3s با Ansible (توصیه‌شده)

**پیش‌نیازها:**
- سرور لینوکسی با دسترسی `sudo`/ریشه و فضای ذخیره‌سازی کافی برای PVCهای Elasticsearch و Logstash
- نصب **Ansible** روی ماشین اجراکننده (`ansible/requirements.yml`) و **Python 3** برای اجرای اسکریپت‌های تحلیل و بنچمارک
- کپی فایل‌های خام ورودی در مسیر `/opt/log-monitoring/data/incoming/` (بدون تغییر فایل اصلی)

**مراحل استقرار:**

۱. فایل‌های پیکربندی و رمزها را بر اساس نمونه‌ها آماده کنید:

```bash
cp ansible/vars/secrets.yml.example ansible/vars/secrets.yml
cp ansible/inventory/vps.example.ini ansible/inventory/vps.ini
```

۲. مقادیر `elastic_password`، `kibana_system_password`، `logstash_writer_password` و `kibana_encryption_key` را در `ansible/vars/secrets.yml` تنظیم کنید (هیچ رمز واقعی نباید در مخزن عمومی ذخیره شود).

۳. پلی‌بوک Ansible را اجرا کنید تا K3s، Namespace، Secretها، Elasticsearch، RBAC، Kibana و Logstash مستقر شوند:

```bash
cd ansible
ansible-galaxy collection install -r requirements.yml
ansible-playbook -i inventory/vps.ini deploy.yml
```
> نکته: در محیط لوکال می‌توانید از `inventory/local.ini` استفاده کنید و در صورت نبود محدودیت اینترنت، تگ یا رول `xray` را نادیده بگیرید (`--skip-tags xray`).

۴. پس از استقرار پایه، Jobهای قالب/ILM، CronJob آرشیو و استک مانیتورینگ را اعمال کنید:

```bash
kubectl apply -f k8s/03c-es-ilm-job.yaml
kubectl wait --for=condition=complete job/es-apply-ilm -n elk --timeout=60s

kubectl apply -f k8s/03b-es-template-job.yaml
kubectl wait --for=condition=complete job/es-apply-templates -n elk --timeout=60s

kubectl apply -f k8s/06-archive-cronjob.yaml
kubectl apply -f k8s/07-monitoring-exporter.yaml
kubectl apply -f k8s/08-prometheus-alertmanager.yaml
```

۵. بررسی سلامت تمام سرویس‌ها:

```bash
kubectl get pods,pvc,cronjobs -n elk
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_cluster/health?pretty"
kubectl exec -n elk deploy/elk-metrics-exporter -- wget -qO- http://127.0.0.1:9114/metrics | grep -E "^elk_(elasticsearch_up|logstash_up)"
```

---

### ۲. راه‌اندازی سریع محلی با Docker Compose

برای تست سریع استک ELK روی ماشین توسعه، فایل `.env` را از روی `.env.example` بسازید و سرویس‌ها را بالا بیاورید:

```bash
cp .env.example .env
# مقادیر رمزها را در .env ویرایش کنید
docker compose up -d
```

> توجه: فایل `docker-compose.yml` سرویس‌های `elasticsearch`، `kibana` و `logstash` را روی `127.0.0.1` (پورت‌های `9200`، `5601` و `9600`) بالا می‌آورد و پوشه `./data/processing` را به صورت Read-Only به Logstash متصل می‌کند.

---

## ورود داده، داشبورد و دسترسی به رابط‌های گرافیکی

انتقال فایل‌ها از `incoming/` به `processing/` به‌صورت اتمیک (`.tmp` سپس `mv`) انجام می‌شود تا Logstash هرگز فایل نیمه‌کاره را نخواند:

```bash
cp /opt/log-monitoring/data/incoming/20231101.json /opt/log-monitoring/data/processing/20231101.tmp
mv -f /opt/log-monitoring/data/processing/20231101.tmp /opt/log-monitoring/data/processing/20231101.json
```

برای ایمپورت داشبورد ۱۴ پنلی در Kibana، از بخش **Stack Management → Saved Objects** فایل `kibana/export.ndjson` را بارگذاری کنید.

برای مشاهده Kibana (`5601`)، Prometheus (`9090`) و Alertmanager (`9093`) بدون باز کردن پورت عمومی، پس از `port-forward` روی `127.0.0.1` از تونل SSH استفاده کنید:

```bash
ssh -L 5601:127.0.0.1:5601 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 root@<SERVER_IP>
```

---

## خلاصه نتایج کلیدی و محدودیت‌های شناخته‌شده

- **صحت داده (Data Integrity):** کل **20,868** رکورد (`20,788` متریک، `76` رویداد GC و `4` رویداد Rotation) با وضعیت `green`، بدون Duplicate و بدون Data Loss ایندکس شدند (`docs/pipeline_vlidation.md`).
- **تحلیل رفتار سرویس (`docs/code_artifacts.md`):** بیشترین پیک CPU کل سیستم (`32.68%` در `2023-11-04 14:38+03:30`) ناشی از پردازش‌های همسایه روی هاست بوده (مصرف CPU خود سرویس در این بازه `0.00%` و بیشینه کل دوره `0.23%`)، اما **Private Memory** سرویس رشد خطی حدود `+5.0 MB` در روز (`534.8 MB` تا `553.7 MB`) هم‌زمان با رشد LOH نشان می‌دهد.
- **کارایی ۱۰x (`reports/performance_baseline.json` و `reports/performance_tuned.json`):** با افزایش `pipeline.batch.size` از `125` به `1000` و `pipeline.batch.delay` از `50ms` به `100ms` (با `4` worker)، میانگین توان پردازش برای **۲۰۸,۶۸۰** رکورد (`390.58 MB`) از **`1,256.7 eps`** به **`1,692.7 eps`** (`+34.7%`) افزایش یافت، زمان کل از `166.06s` به `123.28s` کاهش پیدا کرد و `integrity_pass: true` بدون هیچ Document گمشده یا Rejection ثبت شد.
- **محدودیت‌های شناخته‌شده (Known Limitations):**
  1. در محیط آزمایشی تک‌نود، ارتباط داخلی سرویس‌ها HTTP است و `number_of_replicas: 0` تنظیم شده است.
  2. به دلیل ساختار JSON چندخطی و ثبت آفسِت `sincedb` در سطح خط توسط `file` input، در لحظه توقف ناگهانی (`SIGKILL`/`SIGTERM`) وسط یک رکورد چندخطی، حداکثر **۱ رکوردِ مرز توقف** دو نیم شده و به جای حذف بی‌صدا، در `logs-dlq-*` قرنطینه می‌شود.
  3. حذف و ساخت مجدد پوشه `data/processing` روی هاست باعث تغییر `inode` پوشه و قطع دید `hostPath` در پود در حال اجرا می‌شود و نیازمند ری‌استارت پود Logstash است.

</div>
