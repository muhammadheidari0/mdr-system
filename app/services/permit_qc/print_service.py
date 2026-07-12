from __future__ import annotations

from datetime import datetime
from html import escape as html_escape
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import PermitQcPermit, PermitQcPermitCheck, PermitQcTopic
from app.services.permit_qc.constants import STATION_APPROVED_LOCKED, canonical_station_status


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
        "CONTRACTOR_DRAFT": "در اختیار پیمانکار",
        "INSPECTION_REQUESTED": "درخواست بازرسی",
        "RETURNED_TO_CONTRACTOR": "عودت به پیمانکار",
        "APPROVED_LOCKED": "تایید و قفل شده",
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
            return "مردود / Not OK"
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
    parts = [print_text(topic.category_label, ""), print_text(topic.label, "")]
    if not any(parts):
        parts = [print_text(topic.code)]
    return " / ".join(part for part in parts if part)


def _permit_location_text(permit: PermitQcPermit) -> str:
    elevation = " تا ".join(part for part in [_norm(permit.elevation_start), _norm(permit.elevation_end)] if part)
    parts = [
        _norm(permit.wall_name),
        _norm(permit.floor_label),
        elevation,
    ]
    return " / ".join(part for part in parts if part) or "-"


def _permit_station_rows(permit: PermitQcPermit) -> str:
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
        is_hold_point = bool(getattr(station, "is_hold_point", False))
        hold_note = _cell(getattr(station, "hold_point_note", None), "")
        hold_label = ""
        if is_hold_point:
            hold_label = (
                "Hold Point آزادشده"
                if canonical_station_status(station.status_code) == STATION_APPROVED_LOCKED
                else "Hold Point"
            )
        hold_badge = f'<span class="hold-badge">{_cell(hold_label)}</span>' if hold_label else ""
        hold_note_text = f"<span>{hold_note}</span>" if hold_note else ""

        rows.append(
            f"""
            <tr class="station-break">
              <td colspan="8">
                <strong>ایستگاه: {station_label}</strong>
                {hold_badge}
                <span>سازمان: {org_label}</span>
                <span>وضعیت: {station_status}</span>
                <span>بررسی: {reviewer} - {reviewed_at}</span>
                {hold_note_text}
              </td>
            </tr>
            """
        )

        if not checks:
            rows.append(
                f"""
                <tr>
                  <td>{row_no}</td>
                  <td class="station-title">{station_label}</td>
                  <td colspan="3" class="empty-row compact">آیتم کنترلی ثبت نشده است.</td>
                  <td>{station_status}</td>
                  <td>{reviewer}<small>{reviewed_at}</small></td>
                  <td class="note-cell">{review_note}</td>
                </tr>
                """
            )
            row_no += 1
            continue

        for check in checks:
            rows.append(
                f"""
                <tr>
                  <td>{row_no}</td>
                  <td class="station-title">{station_label}<small>{station_status}</small></td>
                  <td class="ltr code-cell">{_cell(check.check_code)}</td>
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


def _permit_attachment_rows(permit: PermitQcPermit) -> str:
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


def _permit_signature_cells(permit: PermitQcPermit) -> str:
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
        1
        for station in stations
        if bool(station.is_required) and canonical_station_status(station.status_code) == STATION_APPROVED_LOCKED
    )
    check_total = sum(len(list(station.checks or [])) for station in stations)
    hold_point_total = sum(1 for station in stations if bool(getattr(station, "is_hold_point", False)))
    hold_point_released = sum(
        1
        for station in stations
        if bool(getattr(station, "is_hold_point", False))
        and canonical_station_status(station.status_code) == STATION_APPROVED_LOCKED
    )
    title = print_text(permit.title, template_name)

    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>Permit QC - {_cell(permit.permit_no)}</title>
  <style>
    @page {{
      size: A4 landscape;
      margin: 7mm;
      @bottom-left {{
        content: "صفحه " counter(page) " از " counter(pages);
        font-family: Tahoma, Arial, sans-serif;
        font-size: 7pt;
        color: #4b5563;
      }}
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; padding: 0; }}
    body {{
      color: #111827;
      font-family: Tahoma, Arial, sans-serif;
      font-size: 8.8px;
      line-height: 1.35;
      background: #d1d5db;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
    th, td {{ border: 1px solid #1f2937; padding: 3px 4px; vertical-align: middle; }}
    th {{ background: #e5e7eb; color: #111827; font-weight: 900; text-align: center; }}
    tr {{ break-inside: avoid; page-break-inside: avoid; }}
    .print-layout {{
      width: 283mm;
      margin: 0 auto;
      background: #fff;
      box-shadow: 0 2px 10px rgba(15, 23, 42, .22);
    }}
    .print-layout > thead > tr > td,
    .print-layout > tbody > tr > td,
    .print-layout > tfoot > tr > td {{
      border: 0;
      padding: 0;
    }}
    .print-layout > thead {{ display: table-header-group; }}
    .print-layout > tfoot {{ display: table-footer-group; }}
    .print-layout > tbody {{ display: table-row-group; }}
    .page-head {{ padding-bottom: 2mm; }}
    .permit-header {{ display: grid; grid-template-columns: 46mm 1fr 58mm; border: 2px solid #111827; }}
    .brand-cell, .title-cell, .number-cell {{
      min-height: 22mm;
      border-left: 1px solid #111827;
      padding: 4px 6px;
      display: flex;
      flex-direction: column;
      justify-content: center;
    }}
    .number-cell {{ border-left: 0; padding: 0; }}
    .brand-cell {{ text-align: center; }}
    .brand-mark {{ font-weight: 900; font-size: 13px; }}
    .brand-subtitle {{ margin-top: 2px; color: #4b5563; font-size: 8px; font-weight: 800; }}
    .title-cell {{ text-align: center; }}
    .title-fa {{ font-size: 17px; font-weight: 900; }}
    .title-en {{ margin-top: 2px; font-size: 9px; font-weight: 900; color: #1f2937; }}
    .title-sub {{ margin-top: 3px; font-size: 8px; color: #4b5563; font-weight: 800; }}
    .number-grid {{ display: grid; grid-template-columns: 18mm 1fr; height: 100%; }}
    .number-grid span, .number-grid strong {{
      border-bottom: 1px solid #111827;
      padding: 3px 5px;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 7.4mm;
      overflow-wrap: anywhere;
    }}
    .number-grid span {{ background: #f3f4f6; font-weight: 900; }}
    .number-grid strong:last-child, .number-grid span:nth-last-child(2) {{ border-bottom: 0; }}
    .summary {{ display: grid; grid-template-columns: 1fr 1fr 1.2fr .75fr .75fr .9fr 1fr; border: 1px solid #111827; border-top: 0; }}
    .summary div {{
      min-height: 7.6mm;
      border-left: 1px solid #111827;
      padding: 2px 5px;
      display: flex;
      justify-content: space-between;
      gap: 5px;
      align-items: center;
    }}
    .summary div:last-child {{ border-left: 0; }}
    .summary span {{ color: #4b5563; font-weight: 900; white-space: nowrap; }}
    .summary strong {{ color: #111827; font-weight: 900; overflow-wrap: anywhere; }}
    .content-cell {{ padding-top: 2mm !important; }}
    .section-block {{ margin-bottom: 2.2mm; break-inside: avoid; page-break-inside: avoid; }}
    .section-block.allow-break {{ break-inside: auto; page-break-inside: auto; }}
    .section-title {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border: 1px solid #111827;
      border-bottom: 0;
      background: #f3f4f6;
      padding: 3px 6px;
      font-weight: 900;
      break-after: avoid;
      page-break-after: avoid;
    }}
    .section-title small {{ color: #4b5563; font-weight: 800; }}
    .info td:nth-child(odd) {{ width: 23mm; background: #f9fafb; text-align: center; font-weight: 900; }}
    .info td:nth-child(even) {{ text-align: right; font-weight: 800; overflow-wrap: anywhere; }}
    .approval-box {{ display: grid; grid-template-columns: 1fr 1fr 1fr; border: 1px solid #111827; border-top: 0; }}
    .approval-box div {{ min-height: 15mm; border-left: 1px solid #111827; padding: 4px 6px; display: flex; flex-direction: column; gap: 2px; }}
    .approval-box div:last-child {{ border-left: 0; }}
    .approval-box strong {{ font-weight: 900; }}
    .approval-box span {{ color: #4b5563; font-weight: 700; }}
    .checks thead {{ display: table-header-group; }}
    .checks th {{ font-size: 8px; }}
    .checks td {{ text-align: center; font-size: 8px; }}
    .checks tbody tr {{ break-inside: avoid; page-break-inside: avoid; }}
    .checks .desc-cell, .checks .note-cell {{ text-align: right; line-height: 1.4; overflow-wrap: anywhere; }}
    .code-cell {{ font-size: 7.3px !important; overflow-wrap: anywhere; }}
    .station-title {{ background: #fbfdff; color: #111827; font-weight: 900; text-align: right !important; overflow-wrap: anywhere; }}
    .station-title small, td small {{ display: block; margin-top: 1px; color: #4b5563; font-size: 7.2px; font-weight: 800; }}
    .station-break td {{
      background: #eef6ff;
      color: #111827;
      font-weight: 900;
      text-align: right;
      padding: 3px 6px;
    }}
    .station-break span {{ margin-right: 8px; color: #374151; font-weight: 800; }}
    .hold-badge {{
      display: inline-flex;
      align-items: center;
      margin-right: 8px;
      padding: 1px 6px;
      border: 1px solid #92400e;
      border-radius: 999px;
      color: #92400e;
      background: #fffbeb;
      font-size: 7px;
      font-weight: 900;
      white-space: nowrap;
    }}
    .review-row td {{ background: #f9fafb; color: #374151; font-weight: 800; }}
    .empty-row {{ height: 14mm; text-align: center; color: #6b7280; font-weight: 800; }}
    .empty-row.compact {{ height: 8mm; }}
    .attachments-signatures {{ display: grid; grid-template-columns: 1fr 1.25fr; gap: 2.2mm; align-items: start; }}
    .attachments-signatures > div {{ break-inside: avoid; page-break-inside: avoid; }}
    .signatures td {{ height: 22mm; text-align: center; font-weight: 900; }}
    .signature-line {{ display: block; width: 72%; height: 1px; margin: 6mm auto 2px; background: #111827; }}
    .footer-note {{
      border-top: 1px solid #9ca3af;
      padding: 1.8mm 0 0;
      color: #4b5563;
      display: flex;
      direction: ltr;
      justify-content: space-between;
      gap: 8px;
      font-size: 7.8px;
      font-weight: 700;
    }}
    .page-number::after {{ content: counter(page) " / " counter(pages); }}
    .ltr {{ direction: ltr; unicode-bidi: embed; }}
    @media print {{
      body {{ background: #fff; }}
      .print-layout {{ width: 100%; margin: 0; box-shadow: none; }}
      .section-block:last-child {{ margin-bottom: 0; }}
    }}
  </style>
</head>
<body>
  <table class="print-layout">
    <thead>
      <tr>
        <td class="page-head">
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
            <div><span>ایستگاه</span><strong>{approved_total}/{required_total}</strong></div>
            <div><span>کنترل</span><strong>{check_total}</strong></div>
            <div><span>Hold Point</span><strong>{hold_point_released}/{hold_point_total}</strong></div>
            <div><span>چاپ</span><strong class="ltr">{_cell(print_date(printed_at, with_time=True))}</strong></div>
          </section>
        </td>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td class="content-cell">
          <section class="section-block">
            <div class="section-title"><span>مشخصات پرمیت</span><small>Permit Information</small></div>
            <table class="info">
              <tr><td>عنوان</td><td colspan="3">{_cell(title)}</td><td>Template</td><td>{_cell(template_name)}</td></tr>
              <tr><td>نام پروژه</td><td>{_cell(project_name)}</td><td>دیسیپلین</td><td>{_cell(discipline_name)}</td><td>پکیج کاری</td><td class="ltr">{_cell(permit.work_package)}</td></tr>
              <tr><td>پیمانکار</td><td>{_cell(contractor_name)}</td><td>سازمان تاییدکننده</td><td>{_cell(consultant_name)}</td><td>شماره قرارداد</td><td class="ltr">{_cell(permit.contract_number)}</td></tr>
              <tr><td>موضوع قرارداد</td><td colspan="3">{_cell(permit.contract_subject)}</td><td>بلوک قرارداد</td><td>{_cell(permit.contract_block)}</td></tr>
              <tr><td>موقعیت اجرا</td><td colspan="3">{_cell(_permit_location_text(permit))}</td><td>تعداد ایستگاه</td><td>{station_total}</td></tr>
              <tr><td>شرح</td><td colspan="5">{_cell(permit.description)}</td></tr>
            </table>
          </section>

          <section class="section-block">
            <div class="section-title"><span>درخواست پیمانکار و نتیجه کنترل</span><small>Contractor Request & Consultant Review</small></div>
            <div class="approval-box">
              <div>
                <strong>درخواست پیمانکار</strong>
                <span>درخواست اجرای عملیات مطابق مدارک، نقشه‌ها و مشخصات فنی ثبت شد.</span>
                <span>ثبت‌کننده: {_cell(getattr(getattr(permit, "created_by", None), "full_name", None) or permit.created_by_id)}</span>
              </div>
              <div>
                <strong>وضعیت گردش</strong>
                <span>ارسال: {_cell(print_date(permit.submitted_at, with_time=True))}</span>
                <span>تایید نهایی: {_cell(print_date(permit.approved_at, with_time=True))}</span>
              </div>
              <div>
                <strong>نتیجه</strong>
                <span>{_cell(print_status_label(permit.status_code))}</span>
                <span>ایستگاه‌های تایید شده: {approved_total} از {required_total}</span>
                <span>Hold Point آزاد شده: {hold_point_released} از {hold_point_total}</span>
              </div>
            </div>
          </section>

          <section class="section-block allow-break">
            <div class="section-title"><span>شرح موارد کنترلی</span><small>QC Stations & Control Items</small></div>
            <table class="checks">
              <colgroup>
                <col style="width:8mm;">
                <col style="width:32mm;">
                <col style="width:24mm;">
                <col>
                <col style="width:18mm;">
                <col style="width:18mm;">
                <col style="width:25mm;">
                <col style="width:38mm;">
              </colgroup>
              <thead>
                <tr>
                  <th>ردیف</th>
                  <th>ایستگاه</th>
                  <th>کد کنترل</th>
                  <th>شرح کنترل</th>
                  <th>نوع</th>
                  <th>الزام</th>
                  <th>نتیجه</th>
                  <th>یادداشت</th>
                </tr>
              </thead>
              <tbody>{_permit_station_rows(permit)}</tbody>
            </table>
          </section>

          <section class="section-block attachments-signatures">
            <div>
              <div class="section-title"><span>پیوست‌ها</span><small>Attachments</small></div>
              <table class="attachments">
                <thead><tr><th style="width:8mm;">#</th><th>نام فایل</th><th style="width:24mm;">نوع</th><th style="width:34mm;">تاریخ</th></tr></thead>
                <tbody>{_permit_attachment_rows(permit)}</tbody>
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
                  {_permit_signature_cells(permit)}
                </tr>
              </table>
            </div>
          </section>
        </td>
      </tr>
    </tbody>
    <tfoot>
      <tr>
        <td>
          <footer class="footer-note">
            <span>Permit QC - {_cell(permit.permit_no)}</span>
            <span>Printed at: {_cell(print_date(printed_at, with_time=True))} UTC</span>
            <span>Page <span class="page-number"></span></span>
            <span>Generated by MDR / EDMS</span>
          </footer>
        </td>
      </tr>
    </tfoot>
  </table>
</body>
</html>"""
