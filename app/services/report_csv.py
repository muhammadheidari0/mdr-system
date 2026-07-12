from __future__ import annotations

import csv
import json
from datetime import date, datetime
from io import BytesIO, StringIO
from typing import Any, Iterable
from urllib.parse import quote

from fastapi.responses import StreamingResponse


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def dict_rows_csv_response(
    rows: Iterable[dict[str, Any]],
    *,
    filename: str,
    columns: list[str] | None = None,
) -> StreamingResponse:
    materialized = [dict(row or {}) for row in rows]
    fieldnames = list(columns or [])
    seen = set(fieldnames)
    for row in materialized:
        for key in row.keys():
            if key not in seen:
                fieldnames.append(key)
                seen.add(key)

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in materialized:
        writer.writerow({key: _csv_cell(row.get(key)) for key in fieldnames})

    encoded_filename = quote(filename, safe="")
    return StreamingResponse(
        BytesIO(buffer.getvalue().encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{encoded_filename}',
            "Cache-Control": "no-store",
        },
    )
