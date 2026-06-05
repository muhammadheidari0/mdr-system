# Site Logs Test Data

This document defines stable sample data for manual checks, E2E tests, and API regression tests around site logs. Automated tests may generate unique suffixes, but the semantic values below should remain recognizable.

## Identity And Access

| Purpose | Value |
| --- | --- |
| Contractor role category | `contractor` |
| Consultant role category | `consultant` |
| Contractor organization role | `manager` |
| Consultant organization role | `manager` |
| Required contractor permissions | create, update, submit, attachment upload/delete, read |
| Required consultant permissions | read, verify, return, comment, report read |

## Project, Discipline, Organizations, Contract

| Field | Baseline Value |
| --- | --- |
| Project code | `TSEED` or generated `SLP####` |
| Project label | `Test Seed Project` or generated project name |
| Discipline code | `CV` or generated `SLD###` |
| Contractor organization type | `contractor` |
| Consultant organization type | `consultant` |
| Contract number | `CN-SLOG-BASE` or generated `CN-####` |
| Contract subject | `Workshop package baseline` |
| Contract block | `Workshop Block` |

## Dates And Report Metadata

| Purpose | Value |
| --- | --- |
| First daily log date | `2026-06-10T00:00:00` |
| Second daily log date | `2026-06-11T00:00:00` |
| Weekly log date | `2026-06-12T00:00:00` |
| Report type | `DAILY` |
| Work status | `ACTIVE` |
| Shift | `DAY` |
| Weather | `CLEAR` |
| Initial workflow status | `DRAFT` |

## General Summary Text

| Field | Baseline Value |
| --- | --- |
| Current work summary | `Relation site log target` |
| Next plan summary | `Continue rebar and concrete preparation` |
| QC note | `QC snapshot baseline note` |
| Return note | `Revise manpower and attach missing evidence.` |

## Manpower Row

| Field | Baseline Value |
| --- | --- |
| `role_code` | `LAB` |
| `role_label` | `Labor` |
| `work_section_label` | `Concrete crew` |
| `work_location` | `B-Block` |
| `work_floor` | `L2` |
| `claimed_count` | `8` |
| `claimed_hours` | `64` |
| `verified_count` | `7` |
| `verified_hours` | `56` |
| `note` | `Baseline manpower row` |

## Equipment Row

| Field | Baseline Value |
| --- | --- |
| `equipment_code` | `PUMP` |
| `equipment_label` | `Concrete pump` |
| `work_location` | `B-Block` |
| `work_floor` | `L2` |
| `claimed_count` | `1` |
| `claimed_status` | `ACTIVE` |
| `claimed_hours` | `6` |
| `verified_count` | `1` |
| `verified_status` | `ACTIVE` |
| `verified_hours` | `5.5` |
| `note` | `Baseline equipment row` |

## Activity Row And PMS

| Field | First Log Value | Second Log Value |
| --- | --- | --- |
| `activity_code` | `CV-101` | `CV-101` |
| `activity_title` | `Foundation concrete` | `Foundation concrete` |
| `source_system` | `CATALOG` | `CATALOG` |
| `location` | `B-Block` | `B-Block` |
| `floor` | `B2` | `B2` |
| `unit` | `m3` | `m3` |
| `personnel_count` | `12` | `10` |
| `pms_step_code` | `INSTALL` | `INSTALL` |
| `today_quantity` | `4.8` | `3.2` |
| `cumulative_quantity` | `18.2` | `21.4` |
| `activity_status` | `در حال انجام` | `در حال انجام` |
| `note` | `طبق برنامه` | `Continuation baseline` |

PMS catalog baseline:

| Field | Value |
| --- | --- |
| Template code | `TPL-SLOG-BASE` |
| Template title | `Site log baseline PMS` |
| Step 1 | `INSTALL`, title `Install`, weight `80` |
| Step 2 | `QC`, title `QC`, weight `20` |

## Material Row

| Field | First Log Value | Second Log Value |
| --- | --- | --- |
| `material_code` | `MT-22` | `MT-22` |
| `title` | `A3 Size 20 rebar` | `A3 Size 20 rebar` |
| `consumption_location` | `Slab B` | `Slab B` |
| `consumption_floor` | `B3` | `B3` |
| `unit` | `Ton` | `Ton` |
| `incoming_quantity` | `10` | `5` |
| `consumed_quantity` | `4.8` | `2.2` |
| `cumulative_quantity` | `18.2` | `20.4` |
| `note` | `Warehouse B delivery` | `Warehouse B usage` |

Material catalog baseline:

| Field | Value |
| --- | --- |
| Category | `Civil` |
| Main group | `Rebar` |
| Subgroup | `A3` |
| Unit | `Ton` |

## Issue / Risk Row

| Field | Value |
| --- | --- |
| `issue_type` | `MATERIAL` |
| `description` | `Delay in slab formwork delivery` |
| `responsible_party` | `Contractor` |
| `due_date` | `2026-06-12T00:00:00` |
| `status` | `OPEN` |
| `note` | `Follow with procurement` |
| Consultant `review_status` | `APPROVED` |
| Consultant `review_note` | `Accepted with monitoring` |

## Attachment Sample

| Field | Value |
| --- | --- |
| File name | `site-log-baseline.txt` |
| MIME type | `text/plain` |
| Content | `site log baseline attachment` |
| Section code | `REPORT_ATTACHMENT`, `MANPOWER`, `ACTIVITY`, or `MATERIAL` depending on scenario |
| File kind | `attachment` |

## Expected Cumulative Snapshot

For a second log after the first baseline log:

| Section | Match Key Fields | Previous | Today / Consumed | Expected Cumulative |
| --- | --- | ---: | ---: | ---: |
| Activity | `CV-101`, `INSTALL`, `B-Block`, `B2`, `m3` | `18.2` | `3.2` | `21.4` |
| Material | `MT-22`, `Slab B`, `B3`, `Ton` | `18.2` | `2.2` | `20.4` |

## Expected Verification Values

| Section | Field | Value |
| --- | --- | --- |
| Manpower | `verified_count` | `7` |
| Manpower | `verified_hours` | `56` |
| Equipment | `verified_count` | `1` |
| Equipment | `verified_status` | `ACTIVE` |
| Equipment | `verified_hours` | `5.5` |
| Activity | `verified_progress_pct` | `35` |
| Issue | `review_status` | `APPROVED` |
| Issue | `review_note` | `Accepted with monitoring` |

## Report Table Fixture

Use the first and second daily logs plus the weekly log to seed report table checks. Automated tests may create generated codes, but the report rows should still include the semantic values in this document.

Baseline report filters:

| Filter | Value |
| --- | --- |
| `project_code` | Baseline project code |
| `discipline_code` | Baseline discipline code |
| `organization_id` | Baseline contractor organization |
| `organization_contract_id` | Baseline contract ID |
| `log_type` | `DAILY` for daily-only checks, empty for mixed daily/weekly checks |
| `status_code` | `VERIFIED` for verified-only checks, empty for all-status checks |
| `log_date_from` | `2026-06-10` |
| `log_date_to` | `2026-06-12` |
| `search` | `Foundation concrete`, `A3 Size 20 rebar`, `Workshop package baseline`, or baseline log number |
| `sort_by` | `log_no` or `log_date` |
| `sort_dir` | `asc` or `desc` |
| `page_size` | `50` or `5000` |

General report row expectations:

| Field | Expected Value |
| --- | --- |
| `report_section` | `general` |
| `log_no` | Non-empty, starts with `<project_code>-SLOG-` |
| `project_code` | Baseline project code |
| `discipline_code` | Baseline discipline code |
| `organization_name` | Baseline contractor organization name |
| `contract_number` | `CN-SLOG-BASE` or generated `CN-####` |
| `contract_subject` | `Workshop package baseline` |
| `contract_block` | `Workshop Block` |
| `log_type` | `DAILY` or `WEEKLY` |
| `status_code` | `DRAFT`, `SUBMITTED`, `RETURNED`, or `VERIFIED` depending on scenario |
| `claimed_manpower_count` | Sum of manpower claimed counts for the log |
| `verified_manpower_count` | Sum of manpower verified counts for verified logs |
| `claimed_equipment_count` | Sum of equipment claimed counts for the log |
| `verified_equipment_count` | Sum of equipment verified counts for verified logs |
| `activity_count` | Number of activity rows |
| `issue_count` | Number of issue rows |
| `attachment_count` | Number of attachments linked to the log |
| `qc_open_punch_count` | Baseline QC punch value or snapshot override |
| `log_id` | Numeric site log ID |

Section report row expectations:

| Report Section | Required Row Fields |
| --- | --- |
| `manpower` | `log_id`, `row_id`, `role_code`, `role_label`, `work_section_label`, `work_location`, `work_floor`, `claimed_count`, `verified_count`, `count_delta`, `claimed_hours`, `verified_hours`, `hours_delta`, `row_attachment_count` |
| `equipment` | `log_id`, `row_id`, `equipment_code`, `equipment_label`, `work_location`, `work_floor`, `claimed_count`, `verified_count`, `count_delta`, `claimed_status`, `verified_status`, `claimed_hours`, `verified_hours`, `hours_delta`, `row_attachment_count` |
| `activity` | `log_id`, `row_id`, `activity_code`, `activity_title`, `pms_step_title`, `location`, `floor`, `unit`, `today_quantity`, `cumulative_quantity`, `personnel_count`, `claimed_progress_pct`, `verified_progress_pct`, `progress_delta_pct`, `activity_status`, `row_attachment_count` |
| `material` | `log_id`, `row_id`, `material_code`, `material_title`, `consumption_location`, `consumption_floor`, `unit`, `incoming_quantity`, `consumed_quantity`, `cumulative_quantity`, `row_attachment_count` |
| `issue` | `log_id`, `row_id`, `issue_type`, `issue_type_label`, `description`, `responsible_party`, `due_date`, `status`, `note`, `review_note`, `reviewed_by_name`, `reviewed_at`, `row_attachment_count` |

Report summary expectations:

| Summary Field | Expected Behavior |
| --- | --- |
| `total` | Total filtered report rows before pagination |
| `by_status` | Counts grouped by workflow status |
| `by_type` | Counts grouped by log type |
| `draft`, `submitted`, `returned`, `verified` | Status-specific counts |
| `claimed_count`, `verified_count`, `count_delta` | Section totals for manpower/equipment reports |
| `incoming_quantity`, `consumed_quantity`, `cumulative_quantity` | Section totals for material reports |
| `claimed_avg_progress_pct`, `verified_avg_progress_pct`, `progress_delta_pct` | Average progress values where activity progress exists |
| `issue_reviewed_count`, `issue_without_review_count`, `issue_open_count` | Issue report review/open counts |

## CSV And PowerBI Fixture

CSV checks should use the same filters as the JSON report table and compare the CSV header to the JSON `columns` keys for the same `report_section`.

| Item | Expected Value |
| --- | --- |
| General CSV endpoint | `/api/v1/site-logs/reports/table.csv?report_section=general` |
| Section CSV endpoint | `/api/v1/site-logs/reports/table.csv?report_section=material` or another section under test |
| Content type | Contains `text/csv` |
| Encoding | UTF-8 with BOM-compatible output |
| Filename prefix | `site-log-report-<section>-` |
| General header must include | `log_no`, `log_date`, `project_code`, `status_label`, `claimed_manpower_count`, `verified_avg_progress_pct`, `log_id` |
| Material header must include | `material_code`, `material_title`, `consumption_location`, `consumption_floor`, `incoming_quantity`, `consumed_quantity`, `cumulative_quantity`, `log_id`, `row_id` |
| PowerBI allowed scope | `site_logs:report_read` |
| PowerBI allowed section sample | `general` |
| PowerBI denied section sample | `manpower` when token is scoped only to `general` |
| PowerBI allowed project sample | Baseline project code |

Project Control reporting checks should reuse the material report fixture and verify that active filters are preserved in the generated CSV or copied PowerBI link.
