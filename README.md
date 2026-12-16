<div dir="rtl" style="text-align: right;">

# زیرساخت پایش و تحلیل متمرکز لاگ‌ها (ELK on K3s)

این پروژه پیاده‌سازی یک زیرساخت متمرکز برای جمع‌آوری، پردازش و تحلیل لاگ‌ها با **Elasticsearch، Logstash و Kibana** است. سرویس‌ها روی یک کلاستر سبک تک‌نود **K3s** مستقر شده‌اند و کل فرآیند نصب، تنظیمات امنیتی و بررسی سلامت با **Ansible** خودکارسازی شده است.

## ساختار و کامپوننت‌های زیرساخت
تمام سرویس‌ها در Namespace اختصاصی `elk` اجرا می‌شوند:
- **Elasticsearch:** به‌صورت `StatefulSet` تک‌نود با فضای ذخیره‌سازی پایدار (`es-data`) و احراز هویت فعال.
- **Logstash:** به‌صورت `Deployment` با صف پایدار روی دیسک (`Persistent Queue`) و متصل به الاستیک از طریق کاربر محدود `logstash_writer` (بدون دسترسی Superuser).
- **Kibana:** به‌صورت `Deployment` متصل به الاستیک با کاربر `kibana_system`.

برای امنیت بیشتر، پورت‌های `9200`، `5601` و `9600` فقط روی `127.0.0.1` باز شده‌اند و تمام رمزهای عبور از طریق `Kubernetes Secret` (ساخته‌شده توسط Ansible) تزریق می‌شوند.

## پیش‌نیازها
- نصب بودن Python 3 و Ansible روی ماشین اجراکننده
- نصب کالکشن‌های مورد نیاز Ansible:

```bash
cd ansible
ansible-galaxy collection install -r requirements.yml
```

## تنظیمات اولیه و راه‌اندازی

۱. فایل رمزها را از روی نمونه بسازید و مقادیر `elastic_password`، `kibana_system_password`، `logstash_writer_password` و `kibana_encryption_key` (حداقل ۳۲ کاراکتر) را در آن تنظیم کنید:
```bash
cp ansible/vars/secrets.yml.example ansible/vars/secrets.yml
```

۲. **اجرا روی سیستم لوکال (مناسب برای ارزیابی):**
```bash
cd ansible
ansible-playbook -i inventory/local.ini deploy.yml -K
```

۳. **اجرا روی سرور ریموت (VPS):**
ابتدا فایل `ansible/inventory/vps.example.ini` را به `vps.ini` کپی کرده، IP و نام کاربری سرور را وارد کنید و سپس دستور زیر را بزنید:
```bash
cd ansible
ansible-playbook -i inventory/vps.ini deploy.yml -K
```

## بررسی سلامت سرویس‌ها (Health Check)
پس از اتمام اجرا بدون خطا (`failed=0`)، وضعیت سرویس‌ها را چک کنید:

```bash
# هر سه پود باید 1/1 Running و هر دو PVC در وضعیت Bound باشند
kubectl get pods,pvc,svc -n elk

# بررسی سلامت کلاستر Elasticsearch (وضعیت باید green یا yellow باشد)
curl -s -u "elastic:<ELASTIC_PASSWORD>" http://127.0.0.1:9200/_cluster/health?pretty

# تأیید احراز هویت کاربر محدود Logstash
curl -s -u "logstash_writer:<LOGSTASH_WRITER_PASSWORD>" http://127.0.0.1:9200/_security/_authenticate?pretty
```

- **دسترسی به Kibana:** در اجرای لوکال آدرس `http://127.0.0.1:5601` را باز کنید. در اجرای روی VPS ابتدا تانل بزنید (`ssh -L 5601:127.0.0.1:5601 <USER>@<SERVER_IP>`) و سپس همان آدرس را باز کنید.

## مستندات تکمیلی
- جزئیات تصمیمات فنی و Trade-offها (انتخاب K3s، Ansible و پروکسی): `docs/decisions.md`

</div>