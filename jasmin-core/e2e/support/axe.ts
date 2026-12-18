import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { t } from "./i18n";

type Violation = Awaited<ReturnType<AxeBuilder["analyze"]>>["violations"][number];
type ViolationNode = Violation["nodes"][number];

/** The impacts that fail a check; minor and moderate findings don't yet. */
const FAILING_IMPACTS = new Set(["critical", "serious"]);

/**
 * Violations the app has today, each left unchecked for one rule on the
 * elements its selector matches (and inside them); every other rule still runs
 * there. Each is an app defect waiting for its fix: delete the entry with it.
 */
const KNOWN_VIOLATIONS: Array<{ rule: string; selector: string }> = [
  // The account menu's aria-label doesn't contain the user's name it shows.
  { rule: "label-content-name-mismatch", selector: ".user-menu-button" },
  // The credit in the footer and on the login page: its aria-label doesn't
  // contain the visible text.
  {
    rule: "label-content-name-mismatch",
    selector: `[role="button"][aria-label="${t("about.open")}"]`,
  },
  // The share type picker's cards are named after the variation only, not the
  // price and description they show as well.
  { rule: "label-content-name-mismatch", selector: ".ant-card[role='button'][aria-pressed]" },
  // The password strength meter (AntD Progress) has no accessible name.
  { rule: "aria-progressbar-name", selector: ".password-strength-meter" },
  // AntD's Form puts aria-required on a required Select's wrapper div, which
  // has no role that allows it.
  { rule: "aria-allowed-attr", selector: ".ant-select-in-form-item" },
  // AntD's secondary text (colorTextSecondary) is too light in both themes:
  // 3.36:1 on white, 4.4:1 on the dark theme's dialogs. It is translucent, so
  // its measured colour changes with the background and is matched here by
  // class rather than by colour.
  { rule: "color-contrast", selector: ".ant-typography-secondary" },
];

/**
 * Text and background colour pairs below the WCAG AA ratio that come from the
 * theme rather than one element, so they show up wherever the token is used.
 * A finding with any other pair still fails. Delete a pair when its token is
 * fixed.
 */
const KNOWN_LOW_CONTRAST: Array<{ foreground: string; background: string }> = [
  // The primary green as link text on white: 4.2:1.
  { foreground: "#398b54", background: "#ffffff" },
  // The success tag ("Active") on its own tint: 2.2:1.
  { foreground: "#52c41a", background: "#f6ffed" },
  // The office sidebar's selected entry: 4.49:1.
  { foreground: "#226c47", background: "#ceddcf" },
  // Dark theme: the processing tag ("Next payment") on its tint: 1.8:1.
  { foreground: "#572889", background: "#17131d" },
  // Dark theme: the active tab of a dialog (the primary green): 2.17:1.
  { foreground: "#205f3f", background: "#1f1f1f" },
];

function isKnownLowContrast(node: ViolationNode): boolean {
  return node.any.some((check) => {
    const colours = check.data as { fgColor?: string; bgColor?: string } | null;
    return KNOWN_LOW_CONTRAST.some(
      (pair) =>
        pair.foreground === colours?.fgColor && pair.background === colours?.bgColor,
    );
  });
}

/**
 * Waits for the page's running CSS animations and transitions, such as AntD's
 * modal fade-in or a closing dropdown, so axe measures the colours the page
 * settles on rather than a frame of the fade. Infinite ones (spinners) and
 * paused ones would never finish, so they are left alone.
 */
async function animationsSettled(page: Page): Promise<void> {
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter(
          (animation) =>
            animation.playState === "running" &&
            animation.effect?.getComputedTiming().endTime !== Infinity,
        )
        .map((animation) => animation.finished.catch(() => undefined)),
    ),
  );
}

/**
 * Runs axe over the page as it is rendered now, colour contrast included, and
 * fails on every critical or serious violation, listing the rule and the
 * elements it found. The assertion is soft: the flow goes on, and the test
 * fails at its end with every page's findings rather than only the first.
 */
export async function expectNoAccessibilityViolations(
  page: Page,
  pageName: string,
): Promise<void> {
  await animationsSettled(page);
  const rulesWithExceptions = [...new Set(KNOWN_VIOLATIONS.map((entry) => entry.rule))];
  const violations: Violation[] = (
    await new AxeBuilder({ page }).disableRules(rulesWithExceptions).analyze()
  ).violations;
  for (const rule of rulesWithExceptions) {
    let builder = new AxeBuilder({ page }).withRules(rule);
    for (const entry of KNOWN_VIOLATIONS.filter((candidate) => candidate.rule === rule)) {
      builder = builder.exclude(entry.selector);
    }
    violations.push(...(await builder.analyze()).violations);
  }

  const failing = violations
    .filter((violation) => FAILING_IMPACTS.has(violation.impact ?? ""))
    .map((violation) => ({
      rule: violation.id,
      impact: violation.impact,
      help: violation.help,
      elements: violation.nodes
        .filter((node) => violation.id !== "color-contrast" || !isKnownLowContrast(node))
        .map((node) => ({
          target: node.target.join(" "),
          html: node.html,
          summary: node.failureSummary,
        })),
    }))
    .filter((violation) => violation.elements.length > 0);
  expect.soft(failing, `axe on ${pageName}`).toEqual([]);
}
