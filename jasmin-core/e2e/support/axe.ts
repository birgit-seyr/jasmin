import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

type Violation = Awaited<ReturnType<AxeBuilder["analyze"]>>["violations"][number];

/** The impacts that fail a check; minor and moderate findings don't yet. */
const FAILING_IMPACTS = new Set(["critical", "serious"]);

/**
 * Violations the app has today, each left unchecked for one rule on the
 * elements its selector matches (and inside them); every other rule still runs
 * there. Each is an app defect waiting for its fix: delete the entry with it.
 */
const KNOWN_VIOLATIONS: Array<{ rule: string; selector: string }> = [
  // AntD's Form puts aria-required on a required Select, and rc-select 14
  // (antd 5) passes it on to both the combobox input and the wrapper div,
  // whose role doesn't allow it. No Select or Form.Item prop keeps it off the
  // div, so this waits for an antd update that does.
  { rule: "aria-allowed-attr", selector: ".ant-select-in-form-item" },
];

/**
 * Waits for the page's running CSS animations and transitions, such as AntD's
 * modal zoom-in or a closing dropdown, so axe measures the colours the page
 * settles on rather than a frame of the fade. Infinite ones (spinners) and
 * paused ones would never finish, so they are left alone.
 *
 * AntD's motion spends its first frame in a prepare stage, at opacity 0 with
 * no animation yet, and Playwright already counts an element at opacity 0 as
 * visible. Each round therefore lets two frames pass first, so a motion that
 * is about to start has started, and it repeats until none is running.
 */
async function animationsSettled(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));
    for (;;) {
      await nextFrame();
      await nextFrame();
      const running = document
        .getAnimations()
        .filter(
          (animation) =>
            animation.playState === "running" &&
            animation.effect?.getComputedTiming().endTime !== Infinity,
        );
      if (running.length === 0) return;
      await Promise.all(running.map((animation) => animation.finished.catch(() => undefined)));
    }
  });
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
      elements: violation.nodes.map((node) => ({
        target: node.target.join(" "),
        html: node.html,
        summary: node.failureSummary,
      })),
    }));
  expect.soft(failing, `axe on ${pageName}`).toEqual([]);
}
