// The GDPR controller details: each field saves on its own once it is left,
// and only when it changed, so nothing typed is lost on leaving the page or
// when a save reloads the tenant.

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const stable = vi.hoisted(() => ({
  tenantRow: { id: "tenant-1" } as Record<string, unknown>,
  reloaded: null as Record<string, unknown> | null,
  mutate: vi.fn(),
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: stable.tenantRow });
  return {
    useTenant: () =>
      stable.reloaded ? { ...tenant, tenant: stable.reloaded } : tenant,
  };
});

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  useTenantsTenantsPartialUpdate: () => ({ mutate: stable.mutate, isPending: false }),
}));

import VVTControllerFieldsCard from "../VVTControllerFieldsCard";

const LEGAL_FORM = "gdpr.vvt_legal_form";
const DPO = "gdpr.vvt_dpo";

beforeEach(() => {
  for (const key of Object.keys(stable.tenantRow)) {
    if (key !== "id") delete stable.tenantRow[key];
  }
  stable.reloaded = null;
  stable.mutate.mockReset();
});

describe("VVTControllerFieldsCard", () => {
  it("has no save button", () => {
    render(<VVTControllerFieldsCard />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("saves a changed field once it is left, and only that field", async () => {
    stable.tenantRow.legal_form = "eG";
    const user = userEvent.setup();
    render(<VVTControllerFieldsCard />);

    const field = screen.getByLabelText(LEGAL_FORM);
    expect(field).toHaveValue("eG");
    await user.clear(field);
    await user.type(field, "  e.V. ");
    expect(stable.mutate).not.toHaveBeenCalled();
    await user.tab();

    expect(stable.mutate).toHaveBeenCalledTimes(1);
    expect(stable.mutate.mock.calls[0]![0]).toEqual({
      id: "tenant-1",
      data: { legal_form: "e.V." },
    });
  });

  it("saves on Enter too", async () => {
    const user = userEvent.setup();
    render(<VVTControllerFieldsCard />);

    await user.type(screen.getByLabelText(DPO), "Anna Huber{Enter}");

    expect(stable.mutate.mock.calls[0]![0]).toEqual({
      id: "tenant-1",
      data: { dpo: "Anna Huber" },
    });
  });

  it("keeps a half-typed field when a save reloads the tenant", async () => {
    stable.tenantRow.dpo = "Anna Huber";
    const user = userEvent.setup();
    const { rerender } = render(<VVTControllerFieldsCard />);

    await user.type(screen.getByLabelText(LEGAL_FORM), "eG");
    await user.tab();
    await user.type(screen.getByLabelText(DPO), " Mayr");
    stable.reloaded = { id: "tenant-1", legal_form: "eG", dpo: "Anna Huber" };
    rerender(<VVTControllerFieldsCard />);

    expect(screen.getByLabelText(LEGAL_FORM)).toHaveValue("eG");
    expect(screen.getByLabelText(DPO)).toHaveValue("Anna Huber Mayr");
  });

  it("takes over a field another save changed", () => {
    const { rerender } = render(<VVTControllerFieldsCard />);

    stable.reloaded = { id: "tenant-1", supervisory_authority: "BayLDA" };
    rerender(<VVTControllerFieldsCard />);

    expect(
      screen.getByLabelText("gdpr.vvt_supervisory_authority"),
    ).toHaveValue("BayLDA");
  });

  it("doesn't save a field left unchanged", async () => {
    stable.tenantRow.dpo = "Anna Huber";
    const user = userEvent.setup();
    render(<VVTControllerFieldsCard />);

    await user.click(screen.getByLabelText(DPO));
    await user.tab();

    expect(stable.mutate).not.toHaveBeenCalled();
  });
});
