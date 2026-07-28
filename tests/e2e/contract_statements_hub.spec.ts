import { expect, test, type APIRequestContext, type APIResponse, type Page } from "@playwright/test";

import {
  apiLoginToken,
  bearerHeaders,
  navigateToView,
  resolveBaseUrl,
  seedAuthToken,
} from "./helpers";

type ContractStatementContext = {
  projectCode: string;
  disciplineCode: string;
  organizationId: number;
  contractId: number;
  organizationName: string;
  contractNumber: string;
  activityCode: string;
  paymentItemId: number;
  pmsMappingId?: number;
};

function uniqueCode(prefix: string, size = 10): string {
  const stamp = Date.now().toString(36).toUpperCase();
  const random = Math.random().toString(36).replace(/[^a-z0-9]/gi, "").toUpperCase();
  return `${prefix}${stamp}${random}`.slice(0, Math.max(prefix.length + 2, size));
}

async function expectOkJson(response: APIResponse, label: string): Promise<any> {
  const bodyText = await response.text();
  expect(response.ok(), `${label} failed. status=${response.status()} body=${bodyText}`).toBeTruthy();
  if (!bodyText) return {};
  try {
    return JSON.parse(bodyText);
  } catch {
    return {};
  }
}

async function waitForSelectOption(page: Page, selector: string, value: string): Promise<void> {
  await page.waitForFunction(
    ({ selector: targetSelector, value: targetValue }) =>
      Array.from(document.querySelectorAll(`${targetSelector} option`)).some(
        (option) => (option as HTMLOptionElement).value === targetValue
      ),
    { selector, value },
    { timeout: 20_000 }
  );
}

async function seedVerifiedPaymentSource(
  request: APIRequestContext,
  baseUrl: string,
  headers: Record<string, string>,
  options: { verify?: boolean; withPms?: boolean } = {}
): Promise<ContractStatementContext> {
  const jsonHeaders = { ...headers, "Content-Type": "application/json" };
  const projectCode = uniqueCode("CSP", 10);
  const disciplineCode = uniqueCode("CSD", 8);
  const organizationCode = uniqueCode("CSO", 10);
  const organizationName = `Contract Statement Org ${organizationCode}`;
  const contractNumber = `CS-CNT-${uniqueCode("", 6)}`;
  const activityCode = uniqueCode("CSA", 10);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/projects/upsert`, {
      headers: jsonHeaders,
      data: { code: projectCode, project_name: projectCode, name_e: projectCode, is_active: true },
    }),
    "contract statements project upsert"
  );

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/disciplines/upsert`, {
      headers: jsonHeaders,
      data: { code: disciplineCode, name_e: disciplineCode, name_p: disciplineCode },
    }),
    "contract statements discipline upsert"
  );

  const orgBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/organizations/upsert`, {
      headers: jsonHeaders,
      data: {
        code: organizationCode,
        name: organizationName,
        org_type: "contractor",
        is_active: true,
        contracts: [
          {
            contract_number: contractNumber,
            subject: "E2E payment statement contract",
            project_code: projectCode,
          },
        ],
      },
    }),
    "contract statements organization upsert"
  );
  const organizationId = Number(orgBody?.item?.id || orgBody?.id || 0);
  const contractId = Number((orgBody?.item?.contracts || [])[0]?.id || 0);
  expect(organizationId).toBeGreaterThan(0);
  expect(contractId).toBeGreaterThan(0);

  const activityBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-activity-catalog/upsert`, {
      headers: jsonHeaders,
      data: {
        project_code: projectCode,
        organization_id: organizationId,
        activity_code: activityCode,
        activity_title: "E2E contract statement activity",
        default_location: "Zone A",
        default_unit: "m2",
        sort_order: 10,
        is_active: true,
      },
    }),
    "contract statements activity upsert"
  );
  const activityId = Number(activityBody?.item?.id || 0);
  expect(activityId).toBeGreaterThan(0);

  let pmsTemplateId = 0;
  let pmsMappingId = 0;
  if (options.withPms) {
    const pmsBody = await expectOkJson(
      await request.post(`${baseUrl}/api/v1/settings/site-log-pms/templates/upsert`, {
        headers: jsonHeaders,
        data: {
          code: uniqueCode("CSPMS", 12),
          title: "E2E Contract Statement PMS",
          sort_order: 10,
          is_active: true,
          steps: [
            { step_code: "WORK", step_title: "Work Done", weight_pct: 50, sort_order: 10, is_active: true },
            { step_code: "QC", step_title: "QC Accepted", weight_pct: 50, sort_order: 20, is_active: true },
          ],
        },
      }),
      "contract statements pms template upsert"
    );
    pmsTemplateId = Number(pmsBody?.item?.id || 0);
    expect(pmsTemplateId).toBeGreaterThan(0);
    const mappingBody = await expectOkJson(
      await request.post(`${baseUrl}/api/v1/settings/site-log-pms/mappings/apply`, {
        headers: jsonHeaders,
        data: { activity_ids: [activityId], template_id: pmsTemplateId, overwrite: false },
      }),
      "contract statements pms mapping apply"
    );
    pmsMappingId = Number((mappingBody?.items || [])[0]?.pms_mapping_id || 0);
    expect(pmsMappingId).toBeGreaterThan(0);
  }

  const paymentBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/payment-contract-items/upsert`, {
      headers: jsonHeaders,
      data: {
        project_code: projectCode,
        organization_id: organizationId,
        organization_contract_id: contractId,
        item_code: uniqueCode("BOQ", 10),
        title: "E2E payment statement BOQ",
        unit: "m2",
        contract_quantity: 100,
        unit_rate: 20,
        sort_order: 10,
        is_active: true,
      },
    }),
    "contract statements payment boq upsert"
  );
  const paymentItemId = Number(paymentBody?.item?.id || 0);
  expect(paymentItemId).toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-activity-catalog/bulk-update`, {
      headers: jsonHeaders,
      data: { activity_ids: [activityId], payment_contract_item_id: paymentItemId },
    }),
    "contract statements activity boq link"
  );

  const logBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/site-logs/create`, {
      headers: jsonHeaders,
      data: {
        log_type: "DAILY",
        project_code: projectCode,
        discipline_code: disciplineCode,
        organization_id: organizationId,
        log_date: `${new Date().toISOString().slice(0, 10)}T00:00:00`,
        weather: "CLEAR",
        current_work_summary: "E2E source for contract statement.",
        activity_rows: [
          {
            activity_code: activityCode,
            activity_title: "E2E contract statement activity",
            source_system: "CATALOG",
            ...(pmsMappingId ? { pms_mapping_id: pmsMappingId, pms_step_code: "WORK" } : {}),
            block: "Zone A",
            floor: "L01",
            unit: "m2",
            today_quantity: 12.5,
            cumulative_quantity: 12.5,
            sort_order: 0,
          },
        ],
      },
    }),
    "contract statements site log create"
  );
  const logId = Number(logBody?.data?.id || 0);
  expect(logId).toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/site-logs/${logId}/submit`, {
      headers: jsonHeaders,
      data: { note: "E2E submit" },
    }),
    "contract statements site log submit"
  );

  const workBody = await expectOkJson(
    await request.get(
      `${baseUrl}/api/v1/project-control/payment-work-activities?project_code=${projectCode}&activity_code=${activityCode}`,
      { headers }
    ),
    "contract statements payment work list"
  );
  const rowId = Number((workBody?.data || [])[0]?.row_id || 0);
  expect(rowId).toBeGreaterThan(0);

  await expectOkJson(
    await request.patch(`${baseUrl}/api/v1/project-control/payment-work-activities/${rowId}/boq/${paymentItemId}`, {
      headers: jsonHeaders,
      data: { supervisor_approved_quantity: 12.5 },
    }),
    "contract statements boq quantity patch"
  );

  if (options.withPms) {
    await expectOkJson(
      await request.patch(`${baseUrl}/api/v1/project-control/activity-measurements/${rowId}`, {
        headers: jsonHeaders,
        data: { supervisor_pms_step_code: "QC" },
      }),
      "contract statements supervisor pms step patch"
    );
    await expectOkJson(
      await request.post(`${baseUrl}/api/v1/settings/payment-contract-items/${paymentItemId}/pms-rules`, {
        headers: jsonHeaders,
        data: { rules: [{ pms_template_id: pmsTemplateId, unlock_step_code: "QC" }] },
      }),
      "contract statements payment boq pms rule save"
    );
  }

  if (options.verify !== false) {
    await expectOkJson(
      await request.post(`${baseUrl}/api/v1/project-control/activity-measurements/${rowId}/transition`, {
        headers: jsonHeaders,
        data: { target: "VERIFIED" },
      }),
      "contract statements measurement verify"
    );
  }

  return { projectCode, disciplineCode, organizationId, contractId, organizationName, contractNumber, activityCode, paymentItemId, pmsMappingId };
}

async function openContractsHub(page: Page, context: ContractStatementContext, sourceStatus = "READY"): Promise<void> {
  await navigateToView(page, "view-contracts", '[data-nav-target="view-contracts"]');
  const root = page.locator(".contract-statements-root");
  await expect(root).toBeVisible({ timeout: 20_000 });
  await page.locator("[data-nav-target='view-contracts-settings']").click();
  await expect(page.locator("#view-contracts-settings")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("#view-contracts-settings")).toContainText("تنظیمات داخلی قراردادها و صورت‌وضعیت‌ها");
  await expect(page.locator("#view-contracts-settings [data-contracts-settings-tab='payment-boq']")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("#contractsPaymentBoqRoot")).toContainText("BOQ صورت‌وضعیت", { timeout: 20_000 });
  await page.locator("#view-contracts-settings [data-nav-target='view-contracts']").click();
  await expect(root).toBeVisible({ timeout: 20_000 });
  await waitForSelectOption(page, ".contract-statements-root [data-cs-filter='project']", context.projectCode);
  await root.locator("[data-cs-filter='project']").selectOption(context.projectCode);
  await waitForSelectOption(page, ".contract-statements-root [data-cs-filter='organization']", String(context.organizationId));
  await root.locator("[data-cs-filter='organization']").selectOption(String(context.organizationId));
  await waitForSelectOption(page, ".contract-statements-root [data-cs-filter='contract']", String(context.contractId));
  await root.locator("[data-cs-filter='contract']").selectOption(String(context.contractId));
  await root.locator("[data-cs-filter='search']").fill(context.activityCode);
  await root.locator("[data-cs-action='run']").click();
  if (sourceStatus !== "READY") {
    await root.locator("[data-cs-tab='eligible']").click();
    await expect(root.locator(`[data-cs-source-status='${sourceStatus}']`)).toBeVisible({ timeout: 20_000 });
    await root.locator(`[data-cs-source-status='${sourceStatus}']`).click();
  }
  await expect(root.locator("[data-cs-table]")).toContainText(context.activityCode, { timeout: 20_000 });
  await expect(root.locator("[data-cs-table]")).toContainText(
    sourceStatus === "READY" ? "منابع آماده صورت‌وضعیت" : "منابع صورت‌وضعیت",
    { timeout: 20_000 }
  );
}

test("contracts hub creates a draft from eligible sources and shows statement drawer workflow", async ({
  page,
  request,
  baseURL,
}) => {
  const resolvedBaseUrl = resolveBaseUrl(baseURL);
  const token = await apiLoginToken(request, resolvedBaseUrl);
  const headers = bearerHeaders(token);
  const context = await seedVerifiedPaymentSource(request, resolvedBaseUrl, headers, { withPms: true });

  await seedAuthToken(page, request, resolvedBaseUrl);
  await page.goto("/");
  await openContractsHub(page, context);

  const root = page.locator(".contract-statements-root");
  const table = root.locator("[data-cs-table]");
  await expect(root.locator("[data-cs-kpis]")).toContainText("منبع آماده", { timeout: 20_000 });
  await expect(table).toContainText("E2E payment statement BOQ", { timeout: 20_000 });
  await expect(table).toContainText("PMS آزاد", { timeout: 20_000 });

  await table.locator("input[data-cs-source-key]").first().check();
  await expect(root.locator(".cs-selection-bar")).toContainText("۱ منبع انتخاب شده");

  const createResponse = page.waitForResponse(
    (response) => response.url().includes("/api/v1/payment-statements") && response.request().method() === "POST",
    { timeout: 20_000 }
  );
  await root.locator("[data-cs-action='create-draft']").click();
  expect((await createResponse).ok(), await (await createResponse).text()).toBeTruthy();

  await expect(table).toContainText("صورت‌وضعیت‌ها", { timeout: 20_000 });
  await expect(table).toContainText("پیش‌نویس", { timeout: 20_000 });
  await expect(root.locator(".cs-drawer-shell")).toBeVisible({ timeout: 20_000 });
  await expect(root.locator(".cs-drawer-shell")).toContainText("E2E payment statement BOQ");
  await expect(root.locator(".cs-drawer-shell")).toContainText("Mapping");

  await root.locator(".cs-drawer-header [data-cs-action='close-drawer']").click();
  await expect(root.locator(".cs-drawer-shell")).toHaveCount(0);
  await root.locator("[data-cs-tab='eligible']").click();
  await expect(table).toContainText("منبع تاییدشده و مصرف‌نشده‌ای وجود ندارد.", { timeout: 20_000 });
  await root.locator("[data-cs-source-status='RESERVED']").click();
  await expect(table).toContainText("رزرو/مصرف‌شده", { timeout: 20_000 });
  await expect(table).toContainText("E2E payment statement BOQ", { timeout: 20_000 });
  await expect(table.locator("input[data-cs-source-key]").first()).toBeDisabled();

  await root.locator("[data-cs-tab='statements']").click();
  await table.locator("[data-cs-action='detail']").first().click();
  await root.locator(".cs-drawer-shell [data-cs-action='transition'][data-target='SUBMITTED']").click();
  await expect(root.locator(".cs-drawer-shell")).toContainText("ارسال شده", { timeout: 20_000 });
  await root.locator(".cs-drawer-shell [data-cs-action='transition'][data-target='APPROVED']").click();
  await expect(root.locator(".cs-drawer-shell")).toContainText("تایید شده", { timeout: 20_000 });

  const csvResponse = page.waitForResponse(
    (response) => response.url().includes("/api/v1/payment-statements/") && response.url().endsWith(".csv"),
    { timeout: 20_000 }
  );
  await root.locator(".cs-drawer-shell [data-cs-action='download-csv']").click();
  expect((await csvResponse).ok(), await (await csvResponse).text()).toBeTruthy();
});

test("contracts hub creates a draft from measured sources", async ({ page, request, baseURL }) => {
  const resolvedBaseUrl = resolveBaseUrl(baseURL);
  const token = await apiLoginToken(request, resolvedBaseUrl);
  const headers = bearerHeaders(token);
  const context = await seedVerifiedPaymentSource(request, resolvedBaseUrl, headers, { verify: false });

  await seedAuthToken(page, request, resolvedBaseUrl);
  await page.goto("/");
  await openContractsHub(page, context, "MEASURED");

  const root = page.locator(".contract-statements-root");
  const table = root.locator("[data-cs-table]");
  await expect(table).toContainText("اندازه‌گیری‌شده", { timeout: 20_000 });
  await expect(table).toContainText("PENDING_VERIFY", { timeout: 20_000 });
  await table.locator("input[data-cs-source-key]").first().check();
  await expect(root.locator(".cs-selection-bar")).toContainText("۱ منبع انتخاب شده");

  const createResponse = page.waitForResponse(
    (response) => response.url().includes("/api/v1/payment-statements") && response.request().method() === "POST",
    { timeout: 20_000 }
  );
  await root.locator("[data-cs-action='create-draft']").click();
  expect((await createResponse).ok(), await (await createResponse).text()).toBeTruthy();
  await expect(table).toContainText("صورت‌وضعیت‌ها", { timeout: 20_000 });
  await expect(root.locator(".cs-drawer-shell")).toContainText("E2E payment statement BOQ", { timeout: 20_000 });
});
