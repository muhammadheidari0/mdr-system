# Project Control Performance Plan Status

این سند وضعیت بسته شدن پلن بهینه سازی جدول کارکرد و مجموع صورت وضعیت را ثبت می کند. هدف این است که بعد از تغییرات فعلی، مسیر بعدی فقط با metric واقعی انتخاب شود.

## وضعیت فعلی

| فاز | وضعیت | توضیح |
| --- | --- | --- |
| Metric و تست پایه | انجام شده | `_TimingProbe` برای جدول کارکرد، summary و جزئیات BOQ contextهایی مثل `sql_query_count`, `response_bytes`, `row_count`, `page_size`, `quick_filter`, `include_summary`, `include_boq_items` و `include_qc` را ثبت می کند. |
| Backend fast path | انجام شده | مسیر اصلی UI با `include_boq_items=false` و summary جدا، ابتدا scope/filter/quick filter/page را در backend اعمال می کند و فقط همان صفحه serialize می شود. |
| Quick filters server-side | انجام شده | quick filterهای اصلی روی کل dataset کار می کنند و قبل از pagination اعمال می شوند. |
| Summary و مجموع صورت وضعیت | انجام شده | summary جدول جدا مانده است و `payment-work-report?group_by=boq_item` مسیر رسمی مجموع صورت وضعیت است. `include_empty_boq=true/false`، BOQ غیرفعال، مبلغ، مانده و درصد امن تست شده اند. |
| UI scope اصلی | انجام شده | پروژه، چند سازمان، قرارداد، پکیج و جستجو در scope اصلی صفحه هستند. پروژه/چند سازمان داخل advanced filter نیستند. |
| عدم auto-load سنگین | انجام شده | جدول کارکرد بدون scope پروژه، payload خالی نشان می دهد مگر کاربر عمدا گزارش را اجرا کند. |
| Lazy BOQ | انجام شده | جدول اصلی BOQهای ردیف را نمی کشد؛ جزئیات BOQ هنگام باز کردن ردیف خوانده می شود. |
| QC optional | انجام شده | مسیر عادی جدول کارکرد `include_qc=false` می فرستد. QC فقط وقتی لازم است محاسبه/نمایش داده می شود: فیلتر QC، `warning` یا `qc_failed`. مفهوم verify تغییر نکرده است. |
| Cancel request | انجام شده | هنگام refresh/load جدید، request قبلی با `AbortController` لغو می شود. |
| Index هدفمند | عقب افتاده تا metric | index جدید فقط بعد از baseline و `EXPLAIN ANALYZE` اضافه شود. |
| Read model / snapshot | عقب افتاده | فعلا لازم نیست. فقط اگر بعد از metric واقعی، حجم 100k تا 1M هنوز کند بود، read model ساخته شود. |

## Gateهای باقی مانده

- قبل از هر index جدید، یک خروجی baseline از `tools/project_control_perf_probe.py` ذخیره شود.
- قبل و بعد از هر migration index، `tools/project_control_perf_compare.py` اجرا شود.
- اگر quick filter یا summary جدید اضافه شد، تست آن باید ثابت کند فیلتر روی کل dataset اعمال می شود، نه فقط صفحه حاضر.
- تغییر CSV/Power BI فقط با تست قرارداد خروجی انجام شود.

## تصمیم نهایی

پلن فعلی بدون ساخت read model بسته می شود. مسیر فعلی برای ادامه:

1. اجرای metric روی دیتای واقعی یا seed بزرگ.
2. اگر slow path مشخص شد، فقط همان query با `EXPLAIN ANALYZE` بررسی شود.
3. index هدفمند فقط با عدد قبل/بعد اضافه شود.
4. اگر با index و fast path هنوز هدف پاسخ نمی دهد، PR جدا برای `project_control_work_read_model` باز شود.

## تست های تایید این مرحله

```powershell
npm run typecheck
$env:DEBUG='false'; .\.venv\Scripts\python -m pytest -q tests/test_project_control_api.py -k "payment_work_quick_filter or payment_work_summary"
```
