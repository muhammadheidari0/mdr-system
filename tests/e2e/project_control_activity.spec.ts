import { expect, test, type APIRequestContext, type APIResponse, type Locator, type Page } from "@playwright/test";

import {
  apiLoginToken,
  bearerHeaders,
  navigateToView,
  resolveBaseUrl,
  seedAuthToken,
} from "./helpers";

type ProjectControlContext = {
  projectCode: string;
  disciplineCode: string;
  organizationId: number;
  organizationName: string;
  activityCode: string;
  mappingId: number;
  templateCode: string;
  paymentItemId: number;
  logId: number;
  logNo: string;
  workPackage?: string;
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

async function expectOkText(response: APIResponse, label: string): Promise<string> {
  const bodyText = await response.text();
  expect(response.ok(), `${label} failed. status=${response.status()} body=${bodyText}`).toBeTruthy();
  return bodyText;
}

async function seedProjectControlActivity(
  request: APIRequestContext,
  baseUrl: string,
  headers: Record<string, string>,
  options: { linkPermitQc?: boolean; workPackage?: string } = {}
): Promise<ProjectControlContext> {
  const jsonHeaders = { ...headers, "Content-Type": "application/json" };
  const projectCode = uniqueCode("PCP", 10);
  const disciplineCode = uniqueCode("PCD", 8);
  const organizationCode = uniqueCode("PCO", 10);
  const organizationName = `Project Control Contractor ${organizationCode}`;
  const activityCode = uniqueCode("PCA", 10);
  const templateCode = uniqueCode("PMS", 10);
  const workPackage = String(options.workPackage || "").trim();

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/projects/upsert`, {
      headers: jsonHeaders,
      data: {
        code: projectCode,
        project_name: projectCode,
        name_e: projectCode,
        is_active: true,
      },
    }),
    "project control project upsert"
  );

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/disciplines/upsert`, {
      headers: jsonHeaders,
      data: {
        code: disciplineCode,
        name_e: disciplineCode,
        name_p: disciplineCode,
      },
    }),
    "project control discipline upsert"
  );

  const orgBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/organizations/upsert`, {
      headers: jsonHeaders,
      data: {
        code: organizationCode,
        name: organizationName,
        org_type: "contractor",
        is_active: true,
      },
    }),
    "project control organization upsert"
  );
  const organizationId = Number(orgBody?.item?.id || orgBody?.id || 0);
  expect(organizationId).toBeGreaterThan(0);

  const activityBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-activity-catalog/upsert`, {
      headers: jsonHeaders,
      data: {
        project_code: projectCode,
        organization_id: organizationId,
        activity_code: activityCode,
        activity_title: "E2E project control activity",
        work_package: workPackage || null,
        default_location: "Deck A",
        default_unit: "m3",
        sort_order: 10,
        is_active: true,
      },
    }),
    "project control activity upsert"
  );
  const activityId = Number(activityBody?.item?.id || 0);
  expect(activityId).toBeGreaterThan(0);

  const paymentBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/payment-contract-items/upsert`, {
      headers: jsonHeaders,
      data: {
        project_code: projectCode,
        organization_id: organizationId,
        item_code: uniqueCode("BOQ", 10),
        title: "E2E BOQ item",
        unit: "m3",
        contract_quantity: 100,
        unit_rate: 250,
        sort_order: 10,
        is_active: true,
      },
    }),
    "project control payment boq upsert"
  );
  const paymentItemId = Number(paymentBody?.item?.id || 0);
  expect(paymentItemId).toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-activity-catalog/bulk-update`, {
      headers: jsonHeaders,
      data: {
        activity_ids: [activityId],
        payment_contract_item_id: paymentItemId,
      },
    }),
    "project control activity boq link"
  );

  const templateBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-pms/templates/upsert`, {
      headers: jsonHeaders,
      data: {
        code: templateCode,
        title: "E2E PMS",
        sort_order: 10,
        is_active: true,
        steps: [
          { step_code: "WORK", step_title: "Work Done", weight_pct: 70, sort_order: 10, is_active: true },
          { step_code: "QC", step_title: "QC Passed", weight_pct: 30, sort_order: 20, is_active: true },
        ],
      },
    }),
    "project control pms template upsert"
  );
  const templateId = Number(templateBody?.item?.id || 0);
  expect(templateId).toBeGreaterThan(0);

  const mappingBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-pms/mappings/apply`, {
      headers: jsonHeaders,
      data: { activity_ids: [activityId], template_id: templateId, overwrite: false },
    }),
    "project control pms mapping apply"
  );
  const mappingId = Number((mappingBody?.items || [])[0]?.pms_mapping_id || 0);
  expect(mappingId).toBeGreaterThan(0);

  const createBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/site-logs/create`, {
      headers: jsonHeaders,
      data: {
        log_type: "DAILY",
        project_code: projectCode,
        discipline_code: disciplineCode,
        organization_id: organizationId,
        log_date: `${new Date().toISOString().slice(0, 10)}T00:00:00`,
        weather: "CLEAR",
        current_work_summary: "E2E contractor submitted activity for project control.",
        activity_rows: [
          {
            activity_code: activityCode,
            activity_title: "E2E project control activity",
            source_system: "CATALOG",
            pms_mapping_id: mappingId,
            pms_step_code: "WORK",
            block: "Deck A",
            floor: "L01",
            unit: "m3",
            today_quantity: 12.5,
            cumulative_quantity: 44,
            claimed_progress_pct: 42,
            sort_order: 0,
          },
        ],
      },
    }),
    "project control site log create"
  );
  const logId = Number(createBody?.data?.id || 0);
  const logNo = String(createBody?.data?.log_no || "").trim();
  expect(logId).toBeGreaterThan(0);
  expect(logNo).not.toEqual("");

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/site-logs/${logId}/submit`, {
      headers: jsonHeaders,
      data: { note: "E2E submit" },
    }),
    "project control site log submit"
  );

  if (options.linkPermitQc && workPackage) {
    await seedPermitQcAssignment(request, baseUrl, headers, projectCode, disciplineCode, workPackage);
  }

  return { projectCode, disciplineCode, organizationId, organizationName, activityCode, mappingId, templateCode, paymentItemId, logId, logNo, workPackage };
}

async function seedPermitQcAssignment(
  request: APIRequestContext,
  baseUrl: string,
  headers: Record<string, string>,
  projectCode: string,
  disciplineCode: string,
  workPackage: string
): Promise<void> {
  const jsonHeaders = { ...headers, "Content-Type": "application/json" };
  const templateCode = uniqueCode("PQCTPL", 14);
  const templateBody = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/templates/upsert`, {
      headers: jsonHeaders,
      data: {
        code: templateCode,
        name: `Project Control QC ${templateCode}`,
        project_code: projectCode,
        discipline_code: disciplineCode,
        is_active: true,
        is_default: false,
      },
    }),
    "project control permit qc template upsert"
  );
  const templateId = Number(templateBody?.data?.id || 0);
  expect(templateId).toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/template-assignments/upsert`, {
      headers: jsonHeaders,
      data: {
        template_id: templateId,
        project_code: projectCode,
        discipline_code: disciplineCode,
        work_package: workPackage,
        priority: 100,
        is_active: true,
      },
    }),
    "project control permit qc assignment upsert"
  );
}

async function openProjectControlActivity(page: Page, context: ProjectControlContext): Promise<void> {
  await navigateToView(page, "view-consultant", '[data-nav-target="view-consultant"]');
  await expect(page.locator("#view-consultant")).toBeVisible({ timeout: 20_000 });
  await page.locator(".consultant-tab-btn[data-consultant-tab='control']").click();
  await expect(page.locator("#consultant-panel-control")).toHaveClass(/active/, { timeout: 20_000 });
  const root = page.locator(".project-control-root[data-module='consultant'][data-tab='control']");
  await expect(root).toBeVisible({ timeout: 20_000 });
  await expect(root.locator("[data-pc-section='activity']")).toHaveCount(0);
  await expect(root.locator("[data-pc-section='payment']")).toBeVisible({ timeout: 20_000 });
  await expect(root.locator("[data-pc-section='payment']")).toHaveClass(/active/);
  const advancedToggle = root.locator("[data-pc-action='toggle-payment-advanced']");
  await expect(root.locator("[data-pc-filter='project']")).toBeVisible();
  await expect(root.locator("[data-pc-filter='organization_ids']")).toBeVisible();
  await expect(root.locator("[data-pc-filter='organization_contract_id']")).toBeVisible();
  await expect(root.locator("[data-pc-filter='work_package']")).toBeVisible();
  await advancedToggle.click();
  await expect(advancedToggle).toHaveAttribute("aria-expanded", "true");
  await expect(root.locator("[data-pc-filter='project']")).toBeVisible();
  await expect(root.locator("[data-pc-filter='work_package']")).toBeVisible();
  await advancedToggle.click();
  await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
  await expect(root.locator("[data-pc-filter='project']")).toBeVisible();
  await root.locator("[data-pc-filter='project']").selectOption(context.projectCode);
  if (context.workPackage) {
    await root.locator("[data-pc-filter='work_package']").fill(context.workPackage);
  }
  await root.locator("[data-pc-filter='search']").fill(context.activityCode);
  await root.locator("[data-pc-action='run']").first().click();
  await expect(root.locator("[data-pc-table]")).toContainText(context.activityCode, { timeout: 20_000 });
  await expect(root.locator("[data-pc-table]")).toContainText(context.organizationName, { timeout: 20_000 });
  if (context.workPackage) {
    await expect(root.locator("[data-pc-table]")).toContainText(context.workPackage, { timeout: 20_000 });
  }
  await expect(root.locator("[data-pc-pagination]")).toContainText("صفحه 1 از", { timeout: 20_000 });
  await expect(root.locator("[data-pc-pagination]")).toContainText("ردیف در صفحه");
}

async function openFirstPaymentWorkRow(table: Locator): Promise<void> {
  if ((await table.locator("[data-pcw-boq-field='measurement_count']").count()) > 0) return;
  const row = table.locator("[data-pcw-row]").first();
  await expect(row).toBeVisible({ timeout: 20_000 });
  const toggle = row.locator("[data-pc-action='toggle-payment-row']");
  if ((await toggle.getAttribute("aria-expanded")) !== "true") {
    await toggle.click();
  } else {
    await toggle.click();
    await toggle.click();
  }
  await expect(table.locator("[data-pcw-boq-field='measurement_count']").first()).toBeVisible({ timeout: 20_000 });
}

async function waitForPaymentWorkReload(page: Page, action: () => Promise<void>): Promise<void> {
  await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/project-control/payment-work-activities") &&
        !response.url().includes("/summary") &&
        !response.url().includes("/boq") &&
        response.request().method() === "GET",
      { timeout: 20_000 }
    ),
    action(),
  ]);
}

test("project control activity measurements can be edited, verified, drilled down, and exported", async ({
  page,
  request,
  baseURL,
}) => {
  const resolvedBaseUrl = resolveBaseUrl(baseURL);
  const token = await apiLoginToken(request, resolvedBaseUrl);
  const headers = bearerHeaders(token);
  const context = await seedProjectControlActivity(request, resolvedBaseUrl, headers, {
    workPackage: uniqueCode("WP", 12),
  });

  await seedAuthToken(page, request, resolvedBaseUrl);
  await page.goto("/");
  await openProjectControlActivity(page, context);

  const root = page.locator(".project-control-root[data-module='consultant'][data-tab='control']");
  const table = root.locator("[data-pc-table]");
  await expect(root.locator("[data-pc-section='activity']")).toHaveCount(0);
  await expect(table.locator("thead")).toContainText("فعالیت");
  await expect(table.locator("thead")).toContainText("سازمان");
  await expect(table.locator("thead")).toContainText("پکیج");
  await expect(table.locator("thead")).toContainText("BOQ");
  await expect(table.locator("thead")).not.toContainText("QC");
  await expect(table.locator("thead")).toContainText("PMS");
  await expect(table.locator("thead")).not.toContainText("اندازه کارشناس");
  await expect(table.locator("thead")).not.toContainText("اندازه تاییدی سرپرست");
  await expect(table.locator("thead")).not.toContainText("PMS مشاور");
  await expect(table.locator("thead")).not.toContainText("واحد مشاور");
  await expect(table.locator("thead")).not.toContainText("امروز پیمانکار");

  await expect(table.locator("[data-pcm-field='supervisor_today_quantity']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_cumulative_quantity']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_unit']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='specialist_approved_quantity']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_approved_quantity']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='verified_progress_pct']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_pms_step_code']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='qc_status']")).toHaveCount(0);

  await expect(table).toContainText(context.activityCode, { timeout: 20_000 });
  await expect(table).toContainText("0 / 1", { timeout: 20_000 });
  await expect(table.locator("[data-pc-payment-quick='ready']")).toBeVisible({ timeout: 20_000 });
  await waitForPaymentWorkReload(page, () => table.locator("[data-pc-payment-quick='ready']").click());
  await expect(table).toContainText("فعالیتی در این فیلتر سریع وجود ندارد.", { timeout: 20_000 });
  await waitForPaymentWorkReload(page, () => table.locator("[data-pc-payment-quick='all']").click());
  await openFirstPaymentWorkRow(table);
  const boqHeader = table.locator(".pc-payment-boq-table thead").first();
  await expect(boqHeader).toContainText("تعداد");
  await expect(boqHeader).toContainText("طول");
  await expect(boqHeader).toContainText("ارتفاع");
  await expect(boqHeader).toContainText("عرض");
  await expect(boqHeader).toContainText("وزن واحد");
  await expect(boqHeader).toContainText("مقدار سرپرست");
  await expect(boqHeader).not.toContainText("مقدار کارشناس");
  await expect(table.locator("[data-pcw-boq-field='specialist_approved_quantity']")).toHaveCount(0);
  await expect(table.locator("[data-pcw-boq-field='supervisor_approved_quantity']")).toHaveCount(0);

  const countInput = table.locator("[data-pcw-boq-field='measurement_count']").first();
  const lengthInput = table.locator("[data-pcw-boq-field='measurement_length']").first();
  const heightInput = table.locator("[data-pcw-boq-field='measurement_height']").first();
  const widthInput = table.locator("[data-pcw-boq-field='measurement_width']").first();
  const unitWeightInput = table.locator("[data-pcw-boq-field='measurement_unit_weight']").first();
  const calculatedSupervisor = table.locator("[data-pcw-boq-calculated='supervisor_approved_quantity']").first();
  await expect(countInput).toHaveValue("1");
  await expect(lengthInput).toHaveValue("");
  await expect(heightInput).toHaveValue("");
  await expect(widthInput).toHaveValue("");
  await expect(unitWeightInput).toHaveValue("");

  const dimensionPatch = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/project-control/payment-work-activities/") &&
        response.url().includes(`/boq/${context.paymentItemId}`) &&
        response.request().method() === "PATCH" &&
        String(response.request().postData() || "").includes("measurement_width"),
      { timeout: 20_000 }
    ),
    (async () => {
      await countInput.fill("2");
      await lengthInput.fill("3");
      await heightInput.fill("4");
      await widthInput.fill("5");
      await widthInput.press("Enter");
    })(),
  ]);
  expect(dimensionPatch[0].ok(), await dimensionPatch[0].text()).toBeTruthy();
  await expect(table).toContainText("1 / 1", { timeout: 20_000 });
  await expect(calculatedSupervisor).toHaveValue("120", { timeout: 20_000 });
  await waitForPaymentWorkReload(page, () => root.locator("[data-pc-action='run']").first().click());
  await expect(table).toContainText(context.activityCode, { timeout: 20_000 });
  await openFirstPaymentWorkRow(table);
  await expect(table.locator("[data-pcw-boq-calculated='supervisor_approved_quantity']").first()).toHaveValue("120", { timeout: 20_000 });
  await waitForPaymentWorkReload(page, () => table.locator("[data-pc-payment-quick='ready']").click());
  await expect(table).toContainText(context.activityCode, { timeout: 20_000 });
  await waitForPaymentWorkReload(page, () => table.locator("[data-pc-payment-quick='all']").click());

  const transition = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/project-control/activity-measurements/") &&
        response.url().includes("/transition") &&
        response.request().method() === "POST",
      { timeout: 20_000 }
    ),
    table.locator("[data-pc-action='finalize']").first().click(),
  ]);
  expect(transition[0].ok(), await transition[0].text()).toBeTruthy();
  await expect(table).toContainText("نهایی‌شده", { timeout: 20_000 });
  if ((await table.locator("[data-pcw-boq-field='measurement_count']").count()) === 0) {
    await openFirstPaymentWorkRow(table);
  }
  await expect(table.locator("[data-pcw-boq-field='measurement_count']").first()).toBeDisabled();
  await expect(table.locator("[data-pcw-boq-field='measurement_width']").first()).toBeDisabled();
  await expect(table.locator("[data-pcw-boq-calculated='supervisor_approved_quantity']").first()).toBeDisabled();

  const reopenTransition = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/project-control/activity-measurements/") &&
        response.url().includes("/transition") &&
        response.request().method() === "POST" &&
        String(response.request().postData() || "").includes("REOPEN"),
      { timeout: 20_000 }
    ),
    table.locator("[data-pc-action='reopen']").first().click(),
  ]);
  expect(reopenTransition[0].ok(), await reopenTransition[0].text()).toBeTruthy();
  await expect(table).toContainText("اندازه‌گیری‌شده", { timeout: 20_000 });
  if ((await table.locator("[data-pcw-boq-field='measurement_count']").count()) === 0) {
    await openFirstPaymentWorkRow(table);
  }
  await expect(table.locator("[data-pcw-boq-field='measurement_count']").first()).toBeEnabled();
  await expect(table.locator("[data-pcw-boq-field='measurement_width']").first()).toBeEnabled();
  await expect(table.locator("[data-pcw-boq-calculated='supervisor_approved_quantity']").first()).toBeDisabled();

  const csvText = await expectOkText(
    await request.get(
      `${resolvedBaseUrl}/api/v1/project-control/activity-measurements.csv?project_code=${encodeURIComponent(
        context.projectCode
      )}&activity_code=${encodeURIComponent(context.activityCode)}&shape=long`,
      { headers }
    ),
    "project control csv long request"
  );
  expect(csvText).toContain("step_code");
  expect(csvText).toContain("specialist_approved_quantity");
  expect(csvText).toContain(context.activityCode);
  expect(csvText).toContain("WORK");
  expect(csvText).toContain("QC");
});

test("project control activity linked Permit/QC keeps QC fields out of work table", async ({
  page,
  request,
  baseURL,
}) => {
  const resolvedBaseUrl = resolveBaseUrl(baseURL);
  const token = await apiLoginToken(request, resolvedBaseUrl);
  const headers = bearerHeaders(token);
  const context = await seedProjectControlActivity(request, resolvedBaseUrl, headers, {
    linkPermitQc: true,
    workPackage: uniqueCode("WP", 12),
  });

  await seedAuthToken(page, request, resolvedBaseUrl);
  await page.goto("/");
  await openProjectControlActivity(page, context);

  const root = page.locator(".project-control-root[data-module='consultant'][data-tab='control']");
  const table = root.locator("[data-pc-table]");
  await expect(table.locator("[data-pcm-field='qc_status']")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_pms_step_code']")).toHaveCount(0);
  await expect(table.locator("thead")).not.toContainText("ایستگاه QC");
  await expect(table.locator("thead")).not.toContainText("بازخورد فعالیت");
  await expect(table.locator("[data-pcm-qc-stations]")).toHaveCount(0);
  await expect(table.locator("[data-pcm-qc-feedback-status]")).toHaveCount(0);
  await expect(table.locator("[data-pcm-qc-feedback-empty]")).toHaveCount(0);
  await expect(table.locator("[data-pcm-field='supervisor_approved_quantity']")).toHaveCount(0);
  await openFirstPaymentWorkRow(table);
  await expect(table.locator("[data-pcw-boq-calculated='supervisor_approved_quantity']").first()).toBeVisible();
});
