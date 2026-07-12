# Project Control Performance Probe

این سند روش گرفتن baseline برای جدول کارکرد، summary، جزئیات BOQ و مجموع صورت‌وضعیت را مشخص می‌کند. هدف این است که قبل از index، refactor سنگین یا read model، عدد قابل مقایسه داشته باشیم.

## هدف

- زمان پاسخ API برای صفحه ۵۰ ردیفی جدول کارکرد
- زمان پاسخ summary کارت‌ها
- زمان باز شدن جزئیات BOQ یک ردیف
- زمان `payment-work-report?group_by=boq_item`
- حجم response
- مقایسه quick filterها روی کل dataset، نه فقط صفحه حاضر

## پیش‌نیاز

برای دیدن metric داخلی backend، برنامه را با `DEBUG=true` اجرا کنید تا `_TimingProbe` زمان stageها، تعداد SQL query، `response_bytes`، `row_count`، `page_size` و quick filter را log کند.

برای اجرای probe روی API، یک توکن معتبر لازم است:

```powershell
$env:PROJECT_CONTROL_PROBE_TOKEN = "<bearer-token>"
```

اگر endpoint روی session browser کار می‌کند ولی bearer token ندارید، ابتدا از مسیر auth فعلی پروژه یک API token بگیرید یا ابزار را روی محیطی اجرا کنید که header معتبر دارد.

## اجرای baseline جدول کارکرد

```powershell
.\.venv\Scripts\python tools\project_control_perf_probe.py `
  --base-url http://127.0.0.1:8010 `
  --project-code T202 `
  --organization-id 1 `
  --work-package T202-PKG-001 `
  --page-size 50 `
  --repeat 3 `
  --critical-filters-only `
  --probe-boq-detail `
  --payment-summary `
  --out tmp\project-control-perf-baseline.json
```

ابزار به صورت پیش‌فرض برای جدول کارکرد `include_qc=false` می‌فرستد تا رفتار مسیر سبک UI را اندازه بگیرد. quick filterهای `warning` و `qc_failed` در backend همچنان QC لازم خودشان را محاسبه می‌کنند، چون بدون QC معنی ندارند.

برای چند سازمان:

```powershell
.\.venv\Scripts\python tools\project_control_perf_probe.py `
  --base-url http://127.0.0.1:8010 `
  --project-code T202 `
  --organization-id 1 `
  --organization-id 2 `
  --page-size 50 `
  --repeat 3 `
  --critical-filters-only `
  --probe-boq-detail `
  --payment-summary `
  --out tmp\project-control-perf-multi-org.json
```

## quick filterهای سنجیده‌شده

اگر quick filter مشخص نشود، ابزار این موارد را می‌سنجد:

- `all`
- `no_boq`
- `pending`
- `supervisor_done`
- `ready`
- `verified`
- `warning`
- `qc_failed`

برای اجرای محدود:

```powershell
.\.venv\Scripts\python tools\project_control_perf_probe.py `
  --project-code T202 `
  --critical-filters-only
```

برای سنجش تمام quick filterها، `--critical-filters-only` را حذف کنید. برای سنجش جدول همراه payload کامل QC، گزینه `--include-qc` را اضافه کنید.

## خروجی

خروجی JSON شامل این بخش‌هاست:

- `measurements`: هر request، زمان، وضعیت HTTP، حجم response، تعداد ردیف و total
- `summary`: میانگین، کمینه و بیشینه زمان هر endpoint/filter
- `filters`: فیلترهای اعمال‌شده

نمونه کلیدهای مهم:

- `elapsed_ms_avg`
- `response_bytes_avg`
- `last_total`
- `last_row_count`
- `ok_runs`

## معیار مقایسه

برای هر PR بهینه‌سازی، یک فایل قبل و یک فایل بعد نگه دارید:

```text
tmp/project-control-perf-before.json
tmp/project-control-perf-after.json
```

مقایسه:

```powershell
.\.venv\Scripts\python tools\project_control_perf_compare.py `
  tmp\project-control-perf-before.json `
  tmp\project-control-perf-after.json `
  --max-regression-pct 10 `
  --fail-on-regression `
  --out tmp\project-control-perf-compare.md
```

بعد از تغییر باید حداقل یکی از این‌ها بهتر شود و regression جدی نداشته باشیم:

- زمان جدول با `include_boq_items=false`
- زمان summary جدا
- زمان BOQ detail یک ردیف
- زمان `group_by=boq_item`
- حجم response

## EXPLAIN ANALYZE

بعد از مشخص شدن slow path از خروجی probe و logهای `_TimingProbe`، query واقعی همان مسیر را با دیتابیس بررسی کنید:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT ...
```

Index جدید فقط وقتی اضافه شود که قبل/بعد آن با metric قابل دفاع باشد. مسیرهای اولویت‌دار:

- scope پروژه، سازمان، قرارداد، پکیج
- activity code و measurement key
- BOQ mapping
- QC status
- payment work report با `group_by=boq_item`

## Gate

تا وقتی baseline و تست‌ها سبز نباشند، این کارها شروع نشوند:

- migration index جدید
- تغییر جدی query planner
- read model / snapshot
- تغییر قرارداد خروجی CSV یا Power BI
