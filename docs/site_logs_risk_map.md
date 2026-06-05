# Site Logs Risk Map

Use this risk map to decide refactor order and PR size. High-risk areas must be refactored later, after baseline docs and protective tests exist.

## Refactor Gate

- Do not refactor a high-risk area without a passing test that covers its current behavior.
- Do not rename and extract in the same PR.
- Do not change UX, payload shape, permissions, or query behavior in a refactor PR.
- If any baseline checklist scenario fails, stop refactor work and fix the regression first.

## High-Risk Areas

| Area | Why It Is Risky | Required Tests Before Refactor | Refactor Guidance |
| --- | --- | --- | --- |
| `site_logs_ui.ts` action binding | One global event layer controls create, edit, verify, return, row actions, typeahead, attachment actions, and print actions. Small selector changes can affect multiple flows. | E2E/manual coverage for create, submit, verify, return, add/remove row, typeahead, attachment, print. | Extract handlers in small groups. Keep data attributes stable. Do not rename actions during extraction. |
| Form mode and lock behavior | `create`, `edit`, `verify`, and `detail` modes control which fields are editable. Regressions can let consultant edit contractor data or block verification fields. | Tests/manual checks for contractor draft edit, submitted read-only behavior, consultant general info lock, verified fields editability. | Extract mode helpers only after tests. Do not combine with section rendering changes. |
| Attachment flow | Attachments depend on saved log IDs, row IDs, section codes, storage paths, preview/download/delete, and dirty state. | API tests for upload/list/download/preview/delete and manual row-file badge checks. | Refactor storage/API helpers separately from UI preview helpers. Do not change row ID fallback behavior in cleanup PRs. |
| Cumulative snapshot | Correctness depends on project, organization, contract, date ordering, row match keys, and UI recalculation. | API test for `cumulative-snapshot`; UI/manual test for activity/material cumulative auto-fill and read-only fields. | Keep match keys documented. Do not optimize queries until correctness tests exist. |
| Verify workflow | Backend verification updates only consultant-owned fields and must preserve contractor data. | Workflow tests for submit, verify, return, forbidden contractor verified writes, required submitted status. | Split serializers/validators before workflow action extraction. Preserve endpoint paths and payload shape. |
| Report table/CSV/PowerBI contract | Report rows are public integration surfaces for Report Center, CSV exports, PowerBI tokens, and Project Control. Column keys, filter semantics, and section scopes are easy to break during extraction. | API tests for all `report_section` values, JSON column order, CSV header order, permissions, PowerBI project scope, and PowerBI report-section scope. E2E checks for Report Center and Project Control where available. | Extract report column registry and row builders before query optimization. Preserve endpoint paths, query parameter names, CSV column keys, and token-scope behavior. |

## Medium-Risk Areas

| Area | Why It Is Risky | Required Tests Before Refactor | Refactor Guidance |
| --- | --- | --- | --- |
| Catalog/typeahead | Activity, PMS, material title, material category/main group, and legacy values share matching logic. | Tests/manual checks for activity selection, PMS step selection, material category/group/title filtering. | Extract pure matching helpers first. Avoid changing labels or search ranking in refactor PRs. |
| Print/detail rendering | Print and detail views read the same payload but format it differently. Table column drift is easy. | PDF smoke test, print manual check, detail view manual check. | Extract rendering templates without changing markup semantics. Keep column labels stable. |
| Report exports | Report table/CSV combines filters, row expansion, summaries, sorting, and permissions. | `test_site_logs_reports.py` and CSV smoke checks. | Extract report columns and row builders separately from query logic. |
| Project Control reporting integration | Project Control material reports read Site Log report rows, while activity drill-down depends on source site log activity data. Report cleanup can silently break downstream project-control screens. | `tests/e2e/project_control_activity.spec.ts` plus API checks for `report_section=material` and source activity rows. | Keep report-section payloads backward compatible. Do not change Project Control report filters or copied PowerBI link shape during Site Logs refactors. |
| QC snapshot | Counts are derived from related Permit/QC and communication data. | API test for `qc-snapshot` with seeded Permit/QC and NCR sources. | Keep snapshot query behavior stable. Optimize only after timing baseline. |
| Activity catalog/PMS import | Import, mapping, reapply, stale status, and runtime activity options are related. | `test_site_log_catalogs_api.py` import and PMS tests. | Do not refactor import and runtime option serialization in the same PR. |

## Lower-Risk Areas

| Area | Why Lower Risk | Suggested Refactor | Guard |
| --- | --- | --- | --- |
| Label/format helpers | Mostly pure formatting for status, dates, numbers, and display labels. | Move to small utility module or keep grouped near UI bridge. | Snapshot/manual check labels in list/detail/print. |
| Option rendering | Project/status/log type option builders are mostly deterministic. | Extract after label helpers. | Ensure selected/legacy option behavior remains. |
| Static section definitions | Field definitions are declarative but central. | Move only after form rendering tests exist. | Do not rename field keys. |
| HTML escape and text helpers | Pure helper behavior. | Extract with direct unit tests if practical. | No behavior change. |

## Recommended Refactor Order

1. Reporting documentation baseline: checklist and test data for report tables, CSV, PDF, PowerBI, Report Center, and Project Control.
2. Mojibake guard and test fixture encoding cleanup.
3. Protective tests for high-risk reporting and workflow behavior.
4. Extract lower-risk formatting and option helpers.
5. Extract catalog/typeahead pure helpers.
6. Extract print/detail rendering.
7. Extract attachment UI helpers after attachment tests.
8. Extract action handlers and mode/lock helpers after UI workflow tests.
9. Split backend serializers and schemas.
10. Split backend sanitizers/validators.
11. Split backend workflow, reports, attachments, and snapshot helpers.
12. Measure performance.
13. Apply one performance improvement per PR.

## Do Not Combine In One PR

- Extracting a helper and renaming its public data attributes.
- Moving action handlers and changing button/action names.
- Refactoring form mode logic and changing lock/permission behavior.
- Refactoring cumulative snapshot and changing match keys.
- Extracting backend workflow and changing endpoint payload shape.
- Optimizing queries and changing report filters or sorting.
- Updating tests to match a behavior change inside a refactor PR.
- Extending reporting baseline docs and fixing mojibake/test fixture encoding.
- Adding report contract tests and extracting report query/row-builder code.

## Performance Measurement Targets

Capture these before and after performance PRs:

| Metric | How To Measure | Regression Rule |
| --- | --- | --- |
| Site log list load time | Browser devtools or API timing for `/api/v1/site-logs/list` | Must not increase materially from baseline. |
| Drawer open time | Time from row action to populated drawer | Must not increase materially from baseline. |
| Runtime data refresh count | Count calls to `activity-options`, `qc-snapshot`, `cumulative-snapshot` when changing project/contract/date | Must not add duplicate calls. |
| Catalog response time | API timing for `/api/v1/site-logs/catalog` | Must not regress; cache only with invalidation assumptions documented. |
| Bundle size | `npm run build` output for runtime/main chunks | Must not increase without justification. |
