import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  apiLoginToken,
  bearerHeaders,
  navigateToView,
  resolveBaseUrl,
  seedAuthToken,
  waitForAppIdle,
} from "./helpers";

function uniqueCode(prefix: string): string {
  return `${prefix}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`.toUpperCase();
}

async function expectOkJson(response: any, label: string): Promise<any> {
  const bodyText = await response.text();
  expect(response.ok(), `${label} failed. status=${response.status()} body=${bodyText}`).toBeTruthy();
  return bodyText ? JSON.parse(bodyText) : {};
}

async function createPermitSmokeSeed(
  request: APIRequestContext,
  baseUrl: string,
  headers: Record<string, string>
): Promise<{
  projectCode: string;
  disciplineCode: string;
  topicCode: string;
  categoryCode: string;
  assignmentId: number;
  templateName: string;
  workPackage: string;
}> {
  const projectCode = uniqueCode("AQC");
  const disciplineCode = uniqueCode("AD");
  const categoryCode = uniqueCode("CAT");
  const topicCode = uniqueCode("TOP");
  const templateCode = uniqueCode("TPL");
  const activityCode = uniqueCode("ACT");
  const workPackage = uniqueCode("WP");
  const templateName = `Permit Create Smoke ${templateCode}`;

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/projects/upsert`, {
      headers,
      data: {
        code: projectCode,
        name_e: `Project ${projectCode}`,
        name_p: `Project ${projectCode}`,
        is_active: true,
      },
    }),
    "seed project"
  );

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/disciplines/upsert`, {
      headers,
      data: {
        code: disciplineCode,
        name_e: `Discipline ${disciplineCode}`,
        name_p: `Discipline ${disciplineCode}`,
      },
    }),
    "seed discipline"
  );

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/topics/upsert`, {
      headers,
      data: {
        code: topicCode,
        category_code: categoryCode,
        category_label: `Category ${categoryCode}`,
        label: `Topic ${topicCode}`,
        description: "Permit create smoke topic",
        sort_order: 1,
        is_active: true,
      },
    }),
    "seed permit topic"
  );

  const templatePayload = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/templates/upsert`, {
      headers,
      data: {
        code: templateCode,
        name: templateName,
        topic_code: topicCode,
        is_active: true,
        is_default: false,
      },
    }),
    "seed permit template"
  );
  const templateId = Number(templatePayload?.data?.id || 0);
  expect(templateId, "seeded template id").toBeGreaterThan(0);

  const stationPayload = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/templates/${templateId}/stations/upsert`, {
      headers,
      data: {
        station_key: "S1",
        station_label: "Smoke Station",
        is_required: true,
        is_active: true,
        sort_order: 1,
      },
    }),
    "seed permit station"
  );
  const stationId = Number(stationPayload?.data?.stations?.[0]?.id || 0);
  expect(stationId, "seeded station id").toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/templates/${templateId}/checks/upsert`, {
      headers,
      data: {
        station_id: stationId,
        check_code: "CHK_SMOKE",
        check_label: "Smoke check",
        check_type: "BOOLEAN",
        is_required: true,
        is_active: true,
        sort_order: 1,
      },
    }),
    "seed permit check"
  );

  const assignmentPayload = await expectOkJson(
    await request.post(`${baseUrl}/api/v1/permit-qc/template-assignments/upsert`, {
      headers,
      data: {
        template_id: templateId,
        discipline_code: disciplineCode,
        priority: 777,
        is_active: true,
      },
    }),
    "seed permit assignment"
  );
  const assignmentId = Number(assignmentPayload?.data?.id || 0);
  expect(assignmentId, "seeded assignment id").toBeGreaterThan(0);

  await expectOkJson(
    await request.post(`${baseUrl}/api/v1/settings/site-log-activity-catalog/upsert`, {
      headers,
      data: {
        project_code: projectCode,
        activity_code: activityCode,
        activity_title: "Permit create smoke activity",
        work_package: workPackage,
        default_location: "Smoke Zone",
        default_unit: "m2",
        sort_order: 1,
        is_active: true,
      },
    }),
    "seed activity work package"
  );

  return {
    projectCode,
    disciplineCode,
    topicCode,
    categoryCode,
    assignmentId,
    templateName,
    workPackage,
  };
}

async function waitForSelectOption(page: Page, selector: string, value: string): Promise<void> {
  await page.waitForFunction(
    ([targetSelector, targetValue]) => {
      const select = document.querySelector(targetSelector);
      if (!(select instanceof HTMLSelectElement)) return false;
      return Array.from(select.options).some((option) => option.value === targetValue);
    },
    [selector, value],
    { timeout: 20_000 }
  );
}

test("permit create drawer keeps assignment selection while project filters work packages", async ({
  page,
  request,
  baseURL,
}) => {
  const resolvedBaseUrl = resolveBaseUrl(baseURL);
  const token = await apiLoginToken(request, resolvedBaseUrl);
  const headers = bearerHeaders(token);
  const seed = await createPermitSmokeSeed(request, resolvedBaseUrl, headers);

  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") pageErrors.push(message.text());
  });

  await seedAuthToken(page, request, resolvedBaseUrl);
  await page.goto("/");
  await navigateToView(page, "view-contractor", '[data-nav-target="view-contractor"]');
  await expect(page.locator("#view-contractor")).toBeVisible({ timeout: 20_000 });

  await page.locator('.contractor-tab-btn[data-contractor-tab="permit-qc"]').click();
  await expect(page.locator("#contractor-panel-permit-qc")).toHaveClass(/active/, { timeout: 20_000 });
  await expect(page.locator('#contractor-panel-permit-qc [data-pqc-action="open-create"]')).toBeVisible({
    timeout: 20_000,
  });

  await page.locator('#contractor-panel-permit-qc [data-pqc-action="open-create"]').click();
  await expect(page.locator("#pqc-drawer-contractor")).toBeVisible({ timeout: 20_000 });
  await waitForAppIdle(page);
  await expect(page.locator("#pqc-form-title-contractor")).not.toBeVisible();

  await waitForSelectOption(page, "#pqc-form-topic-category-contractor", seed.categoryCode);
  await page.locator("#pqc-form-topic-category-contractor").selectOption(seed.categoryCode);
  await waitForSelectOption(page, "#pqc-form-topic-contractor", seed.topicCode);
  await page.locator("#pqc-form-topic-contractor").selectOption(seed.topicCode);
  await waitForSelectOption(page, "#pqc-form-template-id-contractor", String(seed.assignmentId));
  await page.locator("#pqc-form-template-id-contractor").selectOption(String(seed.assignmentId));
  await expect(page.locator("#pqc-derived-title-summary-contractor")).toContainText(seed.templateName, {
    timeout: 20_000,
  });

  const selectedTopicBeforeProject = await page.locator("#pqc-form-topic-contractor").inputValue();
  const selectedCategoryBeforeProject = await page.locator("#pqc-form-topic-category-contractor").inputValue();
  const selectedAssignmentBeforeProject = await page.locator("#pqc-form-template-id-contractor").inputValue();

  await page.locator('#pqc-drawer-contractor [data-pqc-action="preview-assignment"]').click();
  await expect(page.locator("#pqc-assignment-preview-contractor")).toContainText(seed.templateName, {
    timeout: 20_000,
  });
  await expect(page.locator("body")).not.toContainText("project_code is required");

  await waitForSelectOption(page, "#pqc-form-project-contractor", seed.projectCode);
  await page.locator("#pqc-form-project-contractor").selectOption(seed.projectCode);
  await waitForSelectOption(page, "#pqc-form-work-package-contractor", seed.workPackage);

  await expect(page.locator("#pqc-form-topic-category-contractor")).toHaveValue(selectedCategoryBeforeProject);
  await expect(page.locator("#pqc-form-topic-contractor")).toHaveValue(selectedTopicBeforeProject);
  await expect(page.locator("#pqc-form-template-id-contractor")).toHaveValue(selectedAssignmentBeforeProject);

  await page.locator("#pqc-form-work-package-contractor").selectOption(seed.workPackage);
  await expect(page.locator("#pqc-assignment-preview-contractor")).toContainText(seed.templateName, {
    timeout: 20_000,
  });
  expect(pageErrors.filter((message) => message.includes("loadCatalog is not defined"))).toEqual([]);
});
