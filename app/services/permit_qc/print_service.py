from __future__ import annotations

from datetime import datetime
from html import escape as html_escape
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import PermitQcPermit, PermitQcPermitCheck, PermitQcTopic


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def print_text(value: Any, fallback: str = "-") -> str:
    text = _norm(value)
    return text if text else fallback


def print_date(value: datetime | None, *, with_time: bool = False) -> str:
    if not value:
        return "-"
    if with_time:
        return value.strftime("%Y/%m/%d %H:%M")
    return value.strftime("%Y/%m/%d")


def print_status_label(value: Any) -> str:
    labels = {
        "DRAFT": "پیش نویس",
        "SUBMITTED": "ارسال شده",
        "UNDER_REVIEW": "در حال بررسی",
        "RETURNED": "برگشتی",
        "APPROVED": "تایید شده",
        "REJECTED": "رد شده",
        "CANCELLED": "لغو شده",
        "PENDING": "در انتظار",
    }
    status = _upper(value)
    return labels.get(status, status or "-")


def print_required_label(value: Any) -> str:
    return "اجباری" if bool(value) else "اختیاری"


def print_check_value(row: PermitQcPermitCheck) -> str:
    check_type = _upper(row.check_type)
    if check_type == "BOOLEAN":
        if row.value_bool is True:
            return "قبول / OK"
        if row.value_bool is False:
            return "عدم قبول / Not OK"
        return "-"
    if check_type == "NUMBER":
        return print_text(row.value_number)
    if check_type == "DATE":
        return print_date(row.value_date)
    return print_text(row.value_text)


def _cell(value: Any, fallback: str = "-") -> str:
    return html_escape(print_text(value, fallback))


def _relation_name(row: Any, *names: str) -> str:
    for name in names:
        value = _norm(getattr(row, name, None))
        if value:
            return value
    return ""


def _permit_topic_label(db: Session, permit: PermitQcPermit) -> str:
    if not permit.topic_code:
        return "-"
    topic = db.query(PermitQcTopic).filter(PermitQcTopic.code == _upper(permit.topic_code)).first()
    if not topic:
        return print_text(permit.topic_code)
    parts = [print_text(topic.code), print_text(topic.label, "")]
    return " - ".join(part for part in parts if part)


def _permit_location_text(permit: PermitQcPermit) -> str:
    elevation = " تا ".join(part for part in [_norm(permit.elevation_start), _norm(permit.elevation_end)] if part)
    parts = [
        _norm(permit.wall_name),
        _norm(permit.floor_label),
        elevation,
    ]
    return " / ".join(part for part in parts if part) or "-"


def _permit_print_station_rows(permit: PermitQcPermit) -> str:
    stations = sorted(
        list(permit.stations or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    if not stations:
        return """
          <tr>
            <td colspan="8" class="empty-row">
              برای این پرمیت هنوز ایستگاه کنترلی ثبت نشده است.
            </td>
          </tr>
        """

    rows: list[str] = []
    row_no = 1
    for station in stations:
        checks = sorted(
            list(station.checks or []),
            key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
        )
        station_label = _cell(station.station_label or station.station_key)
        org_label = _cell(getattr(getattr(station, "organization", None), "name", None) or station.organization_id)
        station_status = _cell(print_status_label(station.status_code))
        reviewer = _cell(getattr(getattr(station, "reviewed_by", None), "full_name", None) or station.reviewed_by_id)
        reviewed_at = _cell(print_date(station.reviewed_at, with_time=True))
        review_note = _cell(station.review_note)

        if not checks:
            rows.append(
                f"""
                <tr>
                  <td>{row_no}</td>
                  <td class="station-title">{station_label}<small>{org_label}</small></td>
                  <td colspan="3" class="empty-row compact">آیتم کنترلی ثبت نشده است.</td>
                  <td>{station_status}</td>
                  <td>{reviewer}<small>{reviewed_at}</small></td>
                  <td class="note-cell">{review_note}</td>
                </tr>
                """
            )
            row_no += 1
            continue

        for check_index, check in enumerate(checks):
            station_cells = ""
            if check_index == 0:
                station_cells = (
                    f'<td rowspan="{len(checks)}" class="station-title">{station_label}'
                    f'<small>{org_label}</small><span>{station_status}</span></td>'
                )
            rows.append(
                f"""
                <tr>
                  <td>{row_no}</td>
                  {station_cells}
                  <td class="ltr">{_cell(check.check_code)}</td>
                  <td class="desc-cell">{_cell(check.check_label)}</td>
                  <td>{_cell(check.check_type)}</td>
                  <td>{_cell(print_required_label(check.is_required))}</td>
                  <td>{_cell(print_check_value(check))}</td>
                  <td class="note-cell">{_cell(check.note)}</td>
                </tr>
                """
            )
            row_no += 1

        rows.append(
            f"""
            <tr class="review-row">
              <td></td>
              <td colspan="4">نتیجه بررسی ایستگاه</td>
              <td>{station_status}</td>
              <td>{reviewer}<small>{reviewed_at}</small></td>
              <td class="note-cell">{review_note}</td>
            </tr>
            """
        )
    return "\n".join(rows)


def _permit_print_attachment_rows(permit: PermitQcPermit) -> str:
    attachments = sorted(
        list(permit.attachments or []),
        key=lambda item: (item.uploaded_at or datetime.min, int(item.id or 0)),
    )
    if not attachments:
        return '<tr><td colspan="4" class="empty-row compact">پیوستی ثبت نشده است.</td></tr>'
    return "\n".join(
        f"""
        <tr>
          <td>{index}</td>
          <td class="ltr">{_cell(attachment.file_name)}</td>
          <td>{_cell(attachment.file_kind)}</td>
          <td>{_cell(print_date(attachment.uploaded_at, with_time=True))}</td>
        </tr>
        """
        for index, attachment in enumerate(attachments, 1)
    )


def _permit_print_signature_cells(permit: PermitQcPermit) -> str:
    stations = sorted(
        list(permit.stations or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    cells: list[str] = []
    for station in stations[:3]:
        cells.append(
            f"""
            <td>
              <strong>{_cell(station.station_label or station.station_key)}</strong>
              <span class="signature-line"></span>
              <small>{_cell(getattr(getattr(station, "organization", None), "name", None))}</small>
              <small>{_cell(print_date(station.reviewed_at, with_time=True))}</small>
            </td>
            """
        )
    while len(cells) < 3:
        cells.append(
            """
            <td>
              <strong>مشاور / کنترل کیفیت</strong>
              <span class="signature-line"></span>
              <small>نام، امضا، تاریخ</small>
            </td>
            """
        )
    return "\n".join(cells)


def render_permit_qc_print_html(db: Session, permit: PermitQcPermit) -> str:
    project_name = (
        _relation_name(getattr(permit, "project", None), "name_p", "name_e", "name")
        or print_text(permit.project_code)
    )
    discipline_name = (
        _relation_name(getattr(permit, "discipline", None), "name_p", "name_e", "name")
        or print_text(permit.discipline_code)
    )
    topic_label = _permit_topic_label(db, permit)
    template_name = print_text(getattr(getattr(permit, "template", None), "name", None))
    contractor_name = print_text(getattr(getattr(permit, "contractor_org", None), "name", None))
    consultant_name = print_text(getattr(getattr(permit, "consultant_org", None), "name", None))
    printed_at = datetime.utcnow()

    stations = list(permit.stations or [])
    station_total = len(stations)
    required_total = sum(1 for station in stations if bool(station.is_required))
    approved_total = sum(
        1 for station in stations if bool(station.is_required) and _upper(station.status_code) == "APPROVED"
    )

    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>Permit QC - {_cell(permit.permit_no)}</title>
  <style>
    @page {{ size: A4 landscape; margin: 7mm; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: #111827;
      font-family: Tahoma, Arial, sans-serif;
      font-size: 9.5px;
      line-height: 1.45;
      background: #e5e7eb;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
    th, td {{ border: 1px solid #1f2937; padding: 4px 5px; vertical-align: middle; }}
    th {{ background: #e5e7eb; color: #111827; font-weight: 900; text-align: center; }}
    .sheet {{
      width: 283mm;
      min-height: 196mm;
      margin: 0 auto;
      background: #fff;
      box-shadow: 0 2px 10px rgba(15, 23, 42, .2);
      display: flex;
      flex-direction: column;
      gap: 2.6mm;
    }}
    .permit-header {{ display: grid; grid-template-columns: 46mm 1fr 56mm; border: 2px solid #111827; }}
    .brand-cell, .title-cell, .number-cell {{
      min-height: 25mm;
      border-left: 1px solid #111827;
      padding: 5px 7px;
      display: flex;
      flex-direction: column;
      justify-content: center;
    }}
    .number-cell {{ border-left: 0; padding: 0; }}
    .brand-cell {{ text-align: center; }}
    .brand-mark {{ font-weight: 900; font-size: 14px; }}
    .brand-subtitle {{ margin-top: 2px; color: #4b5563; font-size: 8.5px; font-weight: 800; }}
    .title-cell {{ text-align: center; }}
    .title-fa {{ font-size: 18px; font-weight: 900; }}
    .title-en {{ margin-top: 2px; font-size: 9.5px; font-weight: 900; color: #1f2937; }}
    .title-sub {{ margin-top: 3px; font-size: 8.5px; color: #4b5563; font-weight: 800; }}
    .number-grid {{ display: grid; grid-template-columns: 18mm 1fr; height: 100%; }}
    .number-grid span, .number-grid strong {{
      border-bottom: 1px solid #111827;
      padding: 3px 5px;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 8.2mm;
      overflow-wrap: anywhere;
    }}
    .number-grid span {{ background: #f3f4f6; font-weight: 900; }}
    .summary {{ display: grid; grid-template-columns: repeat(5, 1fr); border: 1px solid #111827; }}
    .summary div {{
      min-height: 9mm;
      border-left: 1px solid #111827;
      padding: 3px 6px;
      display: flex;
      justify-content: space-between;
      gap: 5px;
      align-items: center;
    }}
    .summary div:last-child {{ border-left: 0; }}
    .summary span {{ color: #4b5563; font-weight: 900; }}
    .summary strong {{ color: #111827; font-weight: 900; }}
    .section-title {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border: 1px solid #111827;
      border-bottom: 0;
      background: #f3f4f6;
      padding: 4px 7px;
      font-weight: 900;
    }}
    .section-title small {{ color: #4b5563; font-weight: 800; }}
    .info td:nth-child(odd) {{ width: 24mm; background: #f9fafb; text-align: center; font-weight: 900; }}
    .info td:nth-child(even) {{ text-align: right; font-weight: 800; overflow-wrap: anywhere; }}
    .approval-box {{ display: grid; grid-template-columns: 1fr 1fr 1fr; border: 1px solid #111827; border-top: 0; }}
    .approval-box div {{ min-height: 18mm; border-left: 1px solid #111827; padding: 5px 7px; display: flex; flex-direction: column; gap: 3px; }}
    .approval-box div:last-child {{ border-left: 0; }}
    .approval-box strong {{ font-weight: 900; }}
    .approval-box span {{ color: #4b5563; font-weight: 700; }}
    .checks th {{ font-size: 8.7px; }}
    .checks td {{ text-align: center; font-size: 8.8px; }}
    .checks tbody tr {{ break-inside: avoid; }}
    .checks .desc-cell, .checks .note-cell {{ text-align: right; line-height: 1.65; }}
    .station-title {{ width: 36mm; background: #fbfdff; color: #111827; font-weight: 900; text-align: right !important; }}
    .station-title small, .station-title span, td small {{ display: block; margin-top: 2px; color: #4b5563; font-size: 8px; font-weight: 800; }}
    .review-row td {{ background: #f9fafb; color: #374151; font-weight: 800; }}
    .empty-row {{ height: 17mm; text-align: center; color: #6b7280; font-weight: 800; }}
    .empty-row.compact {{ height: 9mm; }}
    .attachments-signatures {{ display: grid; grid-template-columns: 1fr 1.35fr; gap: 2.6mm; }}
    .signatures td {{ height: 23mm; text-align: center; font-weight: 900; }}
    .signature-line {{ display: block; width: 72%; height: 1px; margin: 7mm auto 2px; background: #111827; }}
    .footer-note {{
      margin-top: auto;
      border-top: 1px solid #9ca3af;
      padding-top: 2mm;
      color: #4b5563;
      display: flex;
      direction: ltr;
      justify-content: space-between;
      gap: 8px;
      font-size: 8.5px;
      font-weight: 700;
    }}
    .ltr {{ direction: ltr; unicode-bidi: embed; }}
    @media print {{ body {{ background: #fff; }} .sheet {{ width: auto; min-height: auto; margin: 0; box-shadow: none; }} }}
  </style>
</head>
<body>
  <main class="sheet">
    <header class="permit-header">
      <div class="brand-cell">
        <div class="brand-mark">MDR / EDMS</div>
        <div class="brand-subtitle">Permit + QC Control</div>
      </div>
      <div class="title-cell">
        <div class="title-fa">برگه پرمیت و کنترل کیفیت</div>
        <div class="title-en">PERMIT + QC CONTROL SHEET</div>
        <div class="title-sub">{_cell(project_name)}</div>
      </div>
      <div class="number-cell">
        <div class="number-grid">
          <span>شماره</span><strong class="ltr">{_cell(permit.permit_no)}</strong>
          <span>وضعیت</span><strong>{_cell(print_status_label(permit.status_code))}</strong>
          <span>تاریخ</span><strong>{_cell(print_date(permit.permit_date))}</strong>
        </div>
      </div>
    </header>

    <section class="summary">
      <div><span>پروژه</span><strong class="ltr">{_cell(permit.project_code)}</strong></div>
      <div><span>دیسیپلین</span><strong class="ltr">{_cell(permit.discipline_code)}</strong></div>
      <div><span>موضوع</span><strong>{_cell(topic_label)}</strong></div>
      <div><span>ایستگاه ها</span><strong>{approved_total}/{required_total}</strong></div>
      <div><span>تاریخ چاپ</span><strong class="ltr">{_cell(print_date(printed_at, with_time=True))}</strong></div>
    </section>

    <section>
      <div class="section-title"><span>مشخصات پرمیت</span><small>Permit Information</small></div>
      <table class="info">
        <tr><td>عنوان</td><td colspan="3">{_cell(permit.title)}</td><td>Template</td><td>{_cell(template_name)}</td></tr>
        <tr><td>نام پروژه</td><td>{_cell(project_name)}</td><td>دیسیپلین</td><td>{_cell(discipline_name)}</td><td>Work Package</td><td class="ltr">{_cell(permit.work_package)}</td></tr>
        <tr><td>پیمانکار</td><td>{_cell(contractor_name)}</td><td>سازمان تاییدکننده</td><td>{_cell(consultant_name)}</td><td>شماره قرارداد</td><td class="ltr">{_cell(permit.contract_number)}</td></tr>
        <tr><td>موضوع قرارداد</td><td colspan="3">{_cell(permit.contract_subject)}</td><td>بلوک قرارداد</td><td>{_cell(permit.contract_block)}</td></tr>
        <tr><td>موقعیت اجرا</td><td colspan="3">{_cell(_permit_location_text(permit))}</td><td>تعداد ایستگاه</td><td>{station_total}</td></tr>
        <tr><td>شرح</td><td colspan="5">{_cell(permit.description)}</td></tr>
      </table>
    </section>

    <section>
      <div class="section-title"><span>درخواست پیمانکار و نتیجه کنترل</span><small>Contractor Request & Consultant Review</small></div>
      <div class="approval-box">
        <div>
          <strong>درخواست پیمانکار</strong>
          <span>درخواست اجرای عملیات مطابق مدارک، نقشه ها و مشخصات فنی ثبت شد.</span>
          <span>ثبت کننده: {_cell(getattr(getattr(permit, "created_by", None), "full_name", None) or permit.created_by_id)}</span>
        </div>
        <div>
          <strong>وضعیت گردش</strong>
          <span>ارسال: {_cell(print_date(permit.submitted_at, with_time=True))}</span>
          <span>تایید نهایی: {_cell(print_date(permit.approved_at, with_time=True))}</span>
        </div>
        <div>
          <strong>نتیجه</strong>
          <span>{_cell(print_status_label(permit.status_code))}</span>
          <span>ایستگاه های تایید شده: {approved_total} از {required_total}</span>
        </div>
      </div>
    </section>

    <section>
      <div class="section-title"><span>شرح موارد کنترلی</span><small>QC Stations & Control Items</small></div>
      <table class="checks">
        <thead>
          <tr>
            <th style="width:8mm;">ردیف</th>
            <th style="width:36mm;">ایستگاه</th>
            <th style="width:24mm;">کد کنترل</th>
            <th>شرح کنترل</th>
            <th style="width:18mm;">نوع</th>
            <th style="width:18mm;">الزام</th>
            <th style="width:28mm;">نتیجه</th>
            <th style="width:42mm;">یادداشت</th>
          </tr>
        </thead>
        <tbody>{_permit_print_station_rows(permit)}</tbody>
      </table>
    </section>

    <section class="attachments-signatures">
      <div>
        <div class="section-title"><span>پیوست ها</span><small>Attachments</small></div>
        <table class="attachments">
          <thead><tr><th style="width:8mm;">#</th><th>نام فایل</th><th style="width:24mm;">نوع</th><th style="width:34mm;">تاریخ</th></tr></thead>
          <tbody>{_permit_print_attachment_rows(permit)}</tbody>
        </table>
      </div>
      <div>
        <div class="section-title"><span>تایید و امضا</span><small>Signatures</small></div>
        <table class="signatures">
          <tr>
            <td>
              <strong>پیمانکار</strong>
              <span class="signature-line"></span>
              <small>{_cell(contractor_name)}</small>
              <small>نام، امضا، تاریخ</small>
            </td>
            {_permit_print_signature_cells(permit)}
          </tr>
        </table>
      </div>
    </section>

    <footer class="footer-note">
      <span>Printed at: {_cell(print_date(printed_at, with_time=True))} UTC</span>
      <span>Permit QC - {_cell(permit.permit_no)}</span>
      <span>Generated by MDR / EDMS</span>
    </footer>
  </main>
</body>
</html>"""
