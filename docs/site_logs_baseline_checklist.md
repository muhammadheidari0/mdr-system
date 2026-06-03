# Site Logs Baseline Checklist

This checklist captures the current expected behavior of the site log module before any cleanup, refactor, or performance work. Every refactor PR must pass this checklist, or the next refactor step must stop until the regression is fixed.

## Gate Rules

- Run this checklist after every site log PR that touches UI, API, reports, attachments, catalogs, or workflow.
- Stop the next phase if any required automated check or manual scenario fails.
- Do not combine behavior changes with refactor PRs. If an expected result needs to change, update this baseline in a dedicated behavior-change PR.
- Use the sample values from `docs/site_logs_test_data.md` wherever possible.

## Automated Gate

- `npm run typecheck` passes.
- `npm run build` passes.
- `pytest -q tests/test_site_logs_api.py tests/test_site_logs_workflow.py tests/test_site_logs_reports.py tests/test_site_log_catalogs_api.py` passes.
- `npm run e2e:site-log-catalogs` passes when the E2E environment is available.

## Manual Baseline Scenarios

### 1. Contractor Creates A Draft Site Log

- Precondition: Contractor user has access to the baseline project, contractor organization, and contract.
- Action:
  - Open contractor execution hub.
  - Open the site log form.
  - Select project, organization, contract subject, daily report type, active work status, day shift, clear weather, and baseline date.
  - Fill management summary fields.
  - Add one manpower row, one equipment row, one activity row, one material row, and one issue row.
  - Save as draft.
- Expected UI:
  - Form remains usable for contractor.
  - Draft appears in the contractor site log list.
  - Row counters reflect meaningful rows.
  - QC summary cards render without blocking save.
- Expected status:
  - `status_code = DRAFT`.
  - `log_no` starts with `<project_code>-SLOG-`.
- Expected data:
  - Contract number, subject, and block are copied from the selected contract.
  - `current_work_summary` and `next_plan_summary` are preserved.
  - Manpower, equipment, activity, material, issue, and attachment row arrays serialize with stable `sort_order`.

### 2. Contractor Reopens And Updates Draft

- Precondition: Scenario 1 draft exists.
- Action:
  - Open the draft from the contractor list.
  - Change a contractor-owned field such as `current_work_summary`, `today_quantity`, or `consumed_quantity`.
  - Save.
  - Reopen the same draft.
- Expected UI:
  - Contractor-owned base and claimed fields are editable while the log is draft.
  - Verified fields remain unavailable to contractor users.
- Expected status:
  - Status remains `DRAFT`.
- Expected data:
  - Edited contractor-owned values persist.
  - Existing row IDs remain stable after save where rows were not deleted.

### 3. Contractor Submits Site Log

- Precondition: A valid active draft exists with at least one meaningful row.
- Action:
  - Click submit.
  - Confirm submission.
- Expected UI:
  - Contractor can no longer edit the submitted log.
  - Submitted log remains visible in the list.
- Expected status:
  - `status_code = SUBMITTED`.
  - `submitted_by_name` and `submitted_at` are populated.
- Expected data:
  - Contractor-entered rows are unchanged.
  - Status timeline includes the transition from draft to submitted.

### 4. Consultant Opens Submitted Log For Verification

- Precondition: Scenario 3 submitted log exists and consultant user has access.
- Action:
  - Open consultant inspection hub.
  - Open the submitted site log for verification.
- Expected UI:
  - Drawer title indicates verification mode.
  - General information and management summary fields are locked.
  - Contractor-owned row fields are locked.
  - Consultant verification fields remain editable where expected, such as verified manpower/equipment quantities and review notes.
  - Verify and return actions are available to consultant.
- Expected status:
  - Status remains `SUBMITTED` until verify or return.
- Expected data:
  - Opening the form does not mutate contractor-entered values.

### 5. Consultant Verifies Site Log

- Precondition: Scenario 4 verification drawer is open.
- Action:
  - Enter verified values for manpower/equipment and any required consultant review fields.
  - Click verify and confirm.
- Expected UI:
  - Log leaves the submitted queue after successful verification.
  - Detail view shows created/submitted/verified signature metadata.
- Expected status:
  - `status_code = VERIFIED`.
  - `verified_by_name` and `verified_at` are populated.
- Expected data:
  - Verified fields persist.
  - Contractor-owned fields remain unchanged.
  - Status timeline includes the transition to verified.

### 6. Consultant Returns Site Log For Revision

- Precondition: Submitted log exists.
- Action:
  - Open verification drawer.
  - Enter a return note.
  - Click return.
- Expected UI:
  - Return without a note is blocked.
  - Returned log becomes editable again for contractor.
- Expected status:
  - `status_code = RETURNED`.
- Expected data:
  - Return comment is stored.
  - Verified identity/date are cleared or remain unset.

### 7. General Information Lock In Consultant Verification

- Precondition: Submitted log opened by consultant in verification mode.
- Action:
  - Try changing project, organization, contract subject, report type, report date, work status, shift, weather, current work summary, and next plan summary.
- Expected UI:
  - All listed controls are disabled/read-only.
  - The Shamsi display date field and calendar button are also disabled.
- Expected status:
  - Status remains `SUBMITTED`.
- Expected data:
  - No general information or management summary value changes before or after verification.

### 8. Activity And Material Cumulative Values

- Precondition: At least one earlier site log exists for the same project/organization/contract and comparable activity/material keys.
- Action:
  - Create a new contractor draft for a later date.
  - Add or select the same activity and material.
  - Enter `today_quantity` for activity and `consumed_quantity` for material.
- Expected UI:
  - Activity `cumulative_quantity` auto-fills as previous cumulative plus today quantity.
  - Material `cumulative_quantity` auto-fills as previous cumulative plus consumed quantity.
  - Cumulative fields are not manually editable.
- Expected status:
  - Draft can still be saved and submitted.
- Expected data:
  - Saved cumulative values match the calculated totals.
  - `cumulative-snapshot` returns the previous baseline used by the UI.

### 9. Row Attachment Upload, Preview, Download, And Delete

- Precondition: Draft or existing log can be saved.
- Action:
  - Upload an attachment for a section row.
  - Preview or download it.
  - Delete it when permissions allow.
- Expected UI:
  - Row file badge updates from empty to attached.
  - Preview opens supported file types and shows a clear unsupported message for unsupported types.
  - Delete removes the linked row attachment from the UI.
- Expected status:
  - Log status does not change because of attachment operations.
- Expected data:
  - Attachment has `section_code`, `file_kind`, and row linkage.
  - Deleted attachment no longer appears in list/row payload.

### 10. Print And PDF

- Precondition: A draft, submitted, or verified log exists with representative rows.
- Action:
  - Open print preview/full print.
  - Download PDF.
- Expected UI:
  - Print output includes general info, summaries, manpower, equipment, activity, material, issue, report attachments, QC, and approval flow.
  - Long row lists are summarized without breaking layout.
- Expected status:
  - Viewing/printing does not mutate workflow status.
- Expected data:
  - PDF response has `application/pdf` content type.
  - PDF filename contains the log number or stable fallback.

