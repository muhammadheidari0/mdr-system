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

