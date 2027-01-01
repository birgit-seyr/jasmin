import type { Locator, Page, Response } from "@playwright/test";
import { expect, test } from "../support/auth";
import { expectNoAccessibilityViolations } from "../support/axe";
import { isoWeek, isoYear, nextMonday } from "../support/dates";
import { t } from "../support/i18n";

// Seeded by seed_e2e_commissioning: harvested, packed and delivered on
// Thursdays (Monday is 0).
const DELIVERY_DAY = 3;
const AMOUNT_PER_SHARE = 2;

test.use({ persona: "office" });

/** An amount in kg as the e2e tenant writes it, in the German number format. */
function kilograms(amount: number): string {
  return amount.toLocaleString("de-DE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

/**
 * Steps a weekly page on from this week to the next and returns the answer to
 * its request to ``path`` for that week. Where a page steps through the days as
 * well, the week's arrows come first.
 */
async function showNextWeek(
  page: Page,
  path: string,
  params: Record<string, string> = {},
): Promise<Response> {
  const monday = nextMonday();
  const expected = {
    year: String(isoYear(monday)),
    delivery_week: String(isoWeek(monday)),
    ...params,
  };
  const loaded = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === "GET" &&
      url.pathname.endsWith(path) &&
      Object.entries(expected).every(
        ([name, value]) => url.searchParams.get(name) === value,
      )
    );
  });
  await page
    .getByRole("button", { name: t("common.next"), exact: true })
    .first()
    .click();
  const response = await loaded;
  expect(response.status(), `${path} for next week`).toBe(200);
  return response;
}

/** The table row being edited. */
function editedRow(page: Page): Locator {
  return page.getByRole("row").filter({
    has: page.getByRole("button", { name: t("table.save"), exact: true }),
  });
}

/** Saves the row being edited and returns the status its write is answered with. */
async function saveRow(page: Page, path: string): Promise<number> {
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() !== "GET" &&
      new URL(response.url()).pathname.startsWith(path),
  );
  await editedRow(page)
    .getByRole("button", { name: t("table.save"), exact: true })
    .click();
  return (await saved).status();
}

/**
 * Picks ``label`` in a select of the row being edited. Typing it first brings
 * it into the open list, which is rendered only in part when it is long.
 */
async function pick(page: Page, select: string, label: string): Promise<void> {
  await editedRow(page).getByRole("combobox", { name: select, exact: true }).fill(label);
  await page.getByTitle(label, { exact: true }).click();
}

test("a forecast article is planned for next week and reaches the packing and the harvest list", async ({
  page,
}) => {
  test.slow();
  const article = `Run${Date.now()} carrots`;
  const articleRow = page.getByRole("row").filter({ hasText: article });
  const editArticleRow = articleRow.getByRole("button", {
    name: t("table.edit"),
    exact: true,
  });
  const addRecord = page.getByRole("button", { name: t("table.add_record"), exact: true });
  const harvestShares = t("commissioning.share_option.HARVEST_SHARE");

  // A new article, for the harvest shares. Their box is ticked only in a row
  // added once the share options are there.
  await page.goto("/commissioning/list-harvest-share-articles");
  await expect(page.getByRole("radio", { name: harvestShares, exact: true })).toBeAttached();
  await addRecord.click();
  await editedRow(page)
    .getByRole("textbox", { name: t("commissioning.name"), exact: true })
    .fill(article);
  await pick(page, t("commissioning.default_movement_unit"), t("commissioning.units.kg"));
  await expect(
    editedRow(page).getByRole("checkbox", { name: harvestShares, exact: true }),
  ).toBeChecked();
  expect(await saveRow(page, "/api/commissioning/share_articles/")).toBe(201);
  await page.getByRole("searchbox", { name: t("table.search_placeholder") }).fill(article);
  await expect(editArticleRow).toBeVisible();
  await expectNoAccessibilityViolations(page, "share articles");

  // Its forecast for next week, for the one size of the harvest share.
  await page.goto("/commissioning/forecast");
  await showNextWeek(page, "/api/commissioning/forecast/");
  await expect(
    page.getByRole("columnheader", { name: t("commissioning.for_shares"), exact: true }),
  ).toBeVisible();
  await addRecord.click();
  await pick(page, t("commissioning.vegetables_and_fruits"), article);
  await editedRow(page)
    .getByRole("textbox", { name: t("commissioning.amount"), exact: true })
    .fill("100");
  await expect(
    editedRow(page).getByRole("checkbox", {
      name: t("commissioning.for_shares"),
      exact: true,
    }),
  ).toBeChecked();
  expect(await saveRow(page, "/api/commissioning/forecast/")).toBe(201);
  await expect(editArticleRow).toBeVisible();
  await expectNoAccessibilityViolations(page, "forecast");

  // The forecast gives the article a row in the planning.
  await page.goto("/commissioning/planning/harvest-shares");
  await showNextWeek(page, "/api/commissioning/harvest_share_planning/");
  await editArticleRow.click();
  await editedRow(page)
    .getByRole("textbox", { name: t("commissioning.M"), exact: true })
    .fill(String(AMOUNT_PER_SHARE));
  expect(await saveRow(page, "/api/commissioning/harvest_share_planning/")).toBe(200);
  await expect(editArticleRow).toBeVisible();
  await expectNoAccessibilityViolations(page, "harvest share planning");

  // The packing list has the amount per box. How many boxes there are depends
  // on the subscriptions booked so far, the member persona's among them.
  await page.goto("/commissioning/packing-list-boxes");
  const packing = await showNextWeek(
    page,
    "/api/commissioning/packing_list/boxes_matrix/",
    { day_number: String(DELIVERY_DAY) },
  );
  const { columns } = (await packing.json()) as { columns: Array<{ count: number }> };
  const boxes = columns.reduce((sum, column) => sum + column.count, 0);
  expect(boxes).toBeGreaterThan(0);
  await expect(
    articleRow.getByRole("cell", { name: kilograms(AMOUNT_PER_SHARE), exact: true }),
  ).toBeVisible();
  await expectNoAccessibilityViolations(page, "packing list");

  // The harvest list has the amount for all boxes. It opens on today's weekday;
  // the week comes last, so its click is what asks for the day wanted.
  await page.goto("/commissioning/harvesting-list");
  const weekday = (new Date().getDay() + 6) % 7;
  const dayArrow = page
    .getByRole("button", {
      name: weekday < DELIVERY_DAY ? t("common.next") : t("common.previous"),
      exact: true,
    })
    .nth(1);
  for (let step = 0; step < Math.abs(DELIVERY_DAY - weekday); step += 1) {
    await dayArrow.click();
  }
  await showNextWeek(page, "/api/commissioning/documentation_summary/summary/", {
    day_number: String(DELIVERY_DAY),
    model: "harvest",
  });
  await expect(
    articleRow.getByRole("cell", {
      name: `${kilograms(AMOUNT_PER_SHARE * boxes)} ${t("commissioning.units.kg")}`,
      exact: true,
    }),
  ).toBeVisible();
  await expectNoAccessibilityViolations(page, "harvest list");
});
