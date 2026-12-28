/**
 * Registration step 6 (done): an applicant who chose a subscription reads what
 * became of it, a reserved place or the waiting list.
 */
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { RegistrationData } from "../../types";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import StepDone from "../StepDone";

const REQUESTED = "auth.registration.done.subscription_requested";
const WAITING_LISTED = "auth.registration.done.subscription_waiting_listed";

function renderDone(data: RegistrationData) {
  render(
    <MemoryRouter>
      <StepDone data={data} update={vi.fn()} next={vi.fn()} back={vi.fn()} />
    </MemoryRouter>,
  );
}

describe("StepDone", () => {
  it("says nothing about a subscription when none was chosen", () => {
    renderDone({ email: "selma@example.com" });

    expect(screen.queryByText(REQUESTED)).not.toBeInTheDocument();
    expect(screen.queryByText(WAITING_LISTED)).not.toBeInTheDocument();
  });

  it("tells the applicant the chosen subscription is requested", () => {
    renderDone({ share_type_variation_id: "stv-1" });

    expect(screen.getByText(REQUESTED)).toBeInTheDocument();
    expect(screen.queryByText(WAITING_LISTED)).not.toBeInTheDocument();
  });

  it("tells the applicant when the subscription joined the waiting list", () => {
    renderDone({
      share_type_variation_id: "stv-1",
      subscription_on_waiting_list: true,
    });

    expect(screen.getByText(WAITING_LISTED)).toBeInTheDocument();
    expect(screen.queryByText(REQUESTED)).not.toBeInTheDocument();
  });
});
