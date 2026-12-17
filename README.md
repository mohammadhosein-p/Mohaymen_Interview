<div dir="rtl" style="text-align: right;">

# زیرساخت پایش و تحلیل متمرکز لاگ (SRE Log Monitoring)

این مخزن پیاده‌سازی زیرساخت متمرکز جمع‌آوری، پردازش، ذخیره‌سازی و پایش لاگ‌های عملکردی سرویس `MSSE.BaseModule` با استفاده از استک **ELK 8.17.0** (Logstash، Elasticsearch، Kibana) روی **K3s** و خودکارسازی استقرار با **Ansible** است.

## ساختار مخزن (بخش‌های فعلی)

```text
log-monitoring/
├── ansible/                  # پلی‌بوک‌ها و رول‌های استقرار K3s و ELK
├── k8s/
│   ├── 02-logstash-configmap.yaml   # تنظیمات logstash.yml و پایپ‌لاین logstash.conf
│   ├── 03b-es-template-job.yaml     # ConfigMap و Job ثبت قالب‌های ES
│   └── 05-logstash.yaml             # Deployment، Service و PVC مربوط به Logstash
├── scripts/
│   └── inspect_logs.py              # تحلیل ساختار، Encoding و آمار مرجع فایل‌های خام
└── docs/
    ├── decisions.md                 # تصمیمات فنی، Trade-offها و محدودیت‌ها
    └── pipeline-validation.md       # گزارش شناخت داده و اعتبارسنجی ورود ۲۰,۸۶۸ رکورد
```

*(مسیرهای مربوط به داشبورد Kibana، ILM، آرشیو خودکار، تست‌های خرابی/کارایی و Runbook در فازهای بعدی اضافه می‌شوند.)*

## پیش‌نیازها و راه‌اندازی

* سرور لینوکسی (یا VM) دارای **K3s** و فضای ذخیره‌سازی کافی برای PVCهای Elasticsearch و Logstash
* **Ansible** روی ماشین اجراکننده
* فایل‌های لاگ ورودی در مسیر جداگانه (فایل‌های اصلی تغییر داده نمی‌شوند)

۱. مقادیر محرمانه (`ELASTIC_PASSWORD`، `LOGSTASH_WRITER_PASSWORD` و سایر متغیرهای موردنیاز) را پیش از اجرا در متغیرهای محیطی یا Secret کوبرنتیز (`elk-secrets` در Namespace `elk`) تنظیم کنید؛ هیچ رمزی در مخزن ذخیره نشده است.

۲. استقرار زیرساخت از طریق پلی‌بوک Ansible موجود در پوشه `ansible/` انجام می‌شود و پس از آن مانیفست‌های قالب و پایپ‌لاین در Namespace `elk` اعمال می‌شوند (ترتیب صحیح: اعمال `03b-es-template-job.yaml` پیش از شروع پردازش توسط Logstash):

```bash
kubectl apply -f k8s/03b-es-template-job.yaml
kubectl wait --for=condition=complete job/es-apply-templates -n elk --timeout=60s
kubectl apply -f k8s/02-logstash-configmap.yaml
kubectl apply -f k8s/05-logstash.yaml
```

*(چون فایل‌های `logstash.yml` و `logstash.conf` با `subPath` مانت شده‌اند، پس از تغییر ConfigMap یک‌بار پود Logstash را مجدداً راه‌اندازی کنید: `kubectl delete pod -n elk -l app=logstash`.)*

۳. بررسی سلامت سرویس‌ها:

```bash
kubectl get pods -n elk
kubectl logs -n elk job/es-apply-templates
curl -s --noproxy '*' http://127.0.0.1:9600/_node/stats/pipelines | head -c 300
```

## ورود داده و دسترسی به Kibana

برای جلوگیری از خوانده شدن فایل نیمه‌کپی‌شده توسط Logstash، فایل‌ها ابتدا از مبدا به `data/incoming/` کپی می‌شوند و سپس به‌صورت اتمیک (با پسوند موقت `.tmp` و `mv`) به `data/processing/` منتقل می‌شوند:

```bash
cp /opt/log-monitoring/data/incoming/20231101.json /opt/log-monitoring/data/processing/20231101.tmp
mv -f /opt/log-monitoring/data/processing/20231101.tmp /opt/log-monitoring/data/processing/20231101.json
```

برای مشاهده لاگ‌ها در محیط گرافیکی بدون باز کردن پورت روی اینترنت، از تونل SSH استفاده کنید:

```bash
ssh -L 5601:127.0.0.1:5601 root@<SERVER_IP>
```

سپس در `http://127.0.0.1:5601` با ایجاد Data View برای الگوی `app-logs-*` روی فیلد `@timestamp` می‌توانید داده‌ها را در Discover ببینید. **نکته:** لاگ‌های ورودی مربوط به `2023-11-01` تا `2023-11-04` هستند؛ بنابراین در Discover بازه زمانی را روی **Absolute** (`2023-10-31` تا `2023-11-05`) قرار دهید.

## اعتبارسنجی سریع ورود داده

```bash
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/app-logs-*/_count?pretty"
curl -s --noproxy '*' -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_cat/indices/app-logs-*,logs-dlq-*?v&s=index"
```

نتیجه فعلی ثبت شده: **20,868** رکورد یکتا در ۵ ایندکس روزانه (`app-logs-2023.10.31` تا `app-logs-2023.11.04`)، همگی در وضعیت `green`. جزئیات کامل در `docs/pipeline-validation.md` قرار دارد.

## وضعیت فعلی و محدودیت‌های شناخته‌شده

* **تکمیل‌شده:** زیرساخت K3s + ELK 8.17.0، امنیت پایه (`logstash_writer` و Secretها)، اسکن فایل‌های خام، Index Templateها، پایپ‌لاین Logstash (BOM، Multiline، `@timestamp`، Idempotency، مسیر اولیه DLQ) و ورود کامل ۴ فایل ورودی.
* **در انتظار تکمیل:** اعتبارسنجی نهایی `by_tag` روی کل داده‌ها، تکمیل تست DLQ برای `unexpected field type` و `truncated record`، ILM/Retention، داشبوردها و Alertهای Kibana، آرشیو خودکار فشرده و دارای متادیتا، تست‌های خرابی و کارایی، طراحی معماری Production و Runbook.
* **محدودیت محیط آزمایشی:** ارتباط داخلی بین سرویس‌ها در کلاستر تک‌نود به‌صورت HTTP است (در طراحی Production از TLS استفاده خواهد شد).

</div>