/**
 * The remittance text's preview shows what the member's bank statement will
 * carry: the SEPA export writes the period as DD.MM.YYYY, whatever date format
 * the tenant picked.
 */
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import { RemittanceTemplateInput } from "../RemittanceTemplateInput";
import type { SettingConfig } from "../SettingsRenderer";

const SETTING: SettingConfig = {
  key: "sepa_remittance_template",
  label: "Remittance text",
  type: "input",
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 2, 10, 12, 0));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("RemittanceTemplateInput preview", () => {
  it("writes the period the way the bank statement shows it", () => {
    render(<RemittanceTemplateInput setting={SETTING} value="{member} {period}" onChange={() => {}} />);

    expect(screen.getByText("Anna Huber 01.03.2026–31.03.2026")).toBeInTheDocument();
  });

  it("falls back to the default text when the template is blank", () => {
    render(<RemittanceTemplateInput setting={SETTING} value="" onChange={() => {}} />);

    expect(screen.getByText("Marillenhof - März 2026")).toBeInTheDocument();
  });
});
