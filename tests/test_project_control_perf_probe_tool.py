from tools.project_control_perf_probe import (
    build_query,
    first_row_id,
    parse_args,
    response_rows,
    response_total,
    run_probe,
    split_csv,
    summarize_measurements,
)
from tools.project_control_perf_compare import compare_reports, format_markdown


def test_project_control_perf_probe_builds_clean_query() -> None:
    assert split_csv(["1, 2", "3"]) == ["1", "2", "3"]

    query = build_query(
        {
            "project_code": "T202",
            "organization_ids": "1,2",
            "include_summary": False,
            "include_boq_items": True,
            "empty": "",
            "none": None,
        }
    )

    assert "project_code=T202" in query
    assert "organization_ids=1%2C2" in query
    assert "include_summary=false" in query
    assert "include_boq_items=true" in query
    assert "empty" not in query
    assert "none" not in query


def test_project_control_perf_probe_reads_common_response_shapes() -> None:
    table_payload = {
        "data": [{"row_id": 42}, {"id": 43}],
        "pagination": {"total": 120},
    }
    detail_payload = {
        "data": {
            "boq_items": [{"id": 1}, {"id": 2}],
        }
    }
    summary_payload = {
        "summary": {"total": 8},
    }

    assert response_rows(table_payload) == 2
    assert response_total(table_payload) == 120
    assert first_row_id(table_payload) == 42
    assert response_rows(detail_payload) == 2
    assert response_total(summary_payload) == 8


def test_project_control_perf_probe_summarizes_measurements() -> None:
    summary = summarize_measurements(
        [
            {
                "name": "payment_work_activities",
                "quick_filter": "all",
                "ok": True,
                "elapsed_ms": 100,
                "response_bytes": 1000,
                "total": 10,
                "row_count": 5,
            },
            {
                "name": "payment_work_activities",
                "quick_filter": "all",
                "ok": True,
                "elapsed_ms": 200,
                "response_bytes": 2000,
                "total": 10,
                "row_count": 5,
            },
            {
                "name": "payment_work_activities_summary",
                "quick_filter": "warning",
                "ok": False,
                "elapsed_ms": 50,
                "response_bytes": 100,
                "total": 3,
                "row_count": 0,
            },
        ]
    )

    activity_summary = summary["payment_work_activities:all"]
    assert activity_summary["runs"] == 2
    assert activity_summary["ok_runs"] == 2
    assert activity_summary["elapsed_ms_avg"] == 150
    assert activity_summary["response_bytes_avg"] == 1500
    assert activity_summary["last_total"] == 10

    warning_summary = summary["payment_work_activities_summary:warning"]
    assert warning_summary["runs"] == 1
    assert warning_summary["ok_runs"] == 0


def test_project_control_perf_probe_matches_ui_fast_path_by_default(monkeypatch) -> None:
    calls = []

    def fake_measurement_record(**kwargs):
        calls.append(kwargs)
        return {
            "name": kwargs["name"],
            "quick_filter": kwargs.get("quick_filter"),
            "ok": True,
            "elapsed_ms": 1,
            "response_bytes": 10,
            "row_count": 0,
            "total": 0,
        }

    monkeypatch.setattr("tools.project_control_perf_probe.measurement_record", fake_measurement_record)

    args = parse_args(
        [
            "--base-url",
            "http://example.test",
            "--project-code",
            "T202",
            "--critical-filters-only",
        ]
    )
    report = run_probe(args)

    table_calls = [call for call in calls if call["name"] == "payment_work_activities"]
    summary_calls = [call for call in calls if call["name"] == "payment_work_activities_summary"]

    assert report["quick_filters"] == ["all", "warning", "qc_failed"]
    assert report["include_qc"] is False
    assert len(table_calls) == 3
    assert len(summary_calls) == 3
    assert all("include_qc=false" in call["url"] for call in table_calls)
    assert any("quick_filter=warning" in call["url"] for call in table_calls)
    assert any("quick_filter=qc_failed" in call["url"] for call in table_calls)


def test_project_control_perf_compare_reports_improvement_and_regression() -> None:
    before = {
        "summary": {
            "payment_work_activities:all": {
                "elapsed_ms_avg": 200,
                "response_bytes_avg": 1000,
                "last_total": 10,
                "ok_runs": 3,
            },
            "payment_work_activities:warning": {
                "elapsed_ms_avg": 100,
                "response_bytes_avg": 1000,
                "last_total": 5,
                "ok_runs": 3,
            },
        }
    }
    after = {
        "summary": {
            "payment_work_activities:all": {
                "elapsed_ms_avg": 150,
                "response_bytes_avg": 900,
                "last_total": 10,
                "ok_runs": 3,
            },
            "payment_work_activities:warning": {
                "elapsed_ms_avg": 120,
                "response_bytes_avg": 1100,
                "last_total": 5,
                "ok_runs": 3,
            },
        }
    }

    rows = compare_reports(before, after, regression_threshold_pct=10)
    by_endpoint = {row["endpoint"]: row for row in rows}

    assert by_endpoint["payment_work_activities:all"]["status"] == "improved"
    assert by_endpoint["payment_work_activities:all"]["delta_pct"] == -25
    assert by_endpoint["payment_work_activities:warning"]["status"] == "regressed"
    assert by_endpoint["payment_work_activities:warning"]["delta_pct"] == 20
    assert "payment_work_activities:all" in format_markdown(rows)
