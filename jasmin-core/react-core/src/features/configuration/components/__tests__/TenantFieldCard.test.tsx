// One of the farm's details on a card of its own: saved on the tenant row once
// the field is left, and only when it changed.

import { act, render, screen } from "@testing-library/react";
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
  tenantRow: {
    id: "tenant-1",
    uid: "ATU12345678",
    email_for_orders: null,
  } as Record<string, unknown>,
  mutate: vi.fn(),
  notifyError: vi.fn(),
  notifySuccess: vi.fn(),
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: stable.tenantRow });
  return { useTenant: () => tenant };
});

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  useTenantsTenantsPartialUpdate: (options: {
    mutation: { onError: (error?: unknown) => void; onSuccess: () => void };
  }) => ({
    mutate: (...args: unknown[]) => stable.mutate(options, ...args),
  }),
}));

vi.mock("@shared/utils", () => ({
  notify: {
    error: (message: string) => stable.notifyError(message),
    success: (message: string) => stable.notifySuccess(message),
  },
}));

import TenantFieldCard from "../TenantFieldCard";

const UID = "tenant.organization.uid";
const ORDER_EMAIL = "tenant.email_for_orders";

const renderUid = () =>
  render(
    <TenantFieldCard
      field="uid"
      label={UID}
      description="tenant.organization.uid_desc"
    />,
  );

beforeEach(() => {
  stable.mutate.mockReset();
  stable.notifyError.mockReset();
  stable.notifySuccess.mockReset();
});

describe("TenantFieldCard", () => {
  it("shows the stored value and explains it", () => {
    renderUid();

    expect(screen.getByRole("textbox", { name: UID })).toHaveValue("ATU12345678");
    expect(screen.getByText("tenant.organization.uid_desc")).toBeInTheDocument();
  });

  it("saves a changed value on the tenant row once the field is left", async () => {
    const user = userEvent.setup();
    renderUid();

    const field = screen.getByRole("textbox", { name: UID });
    await user.clear(field);
    await user.type(field, " ATU87654321 ");
    await user.tab();

    expect(stable.mutate).toHaveBeenCalledTimes(1);
    expect(stable.mutate.mock.calls[0]![1]).toEqual({
      id: "tenant-1",
      data: { uid: "ATU87654321" },
    });
  });

  it("saves nothing when the field is left unchanged", async () => {
    const user = userEvent.setup();
    renderUid();

    await user.click(screen.getByRole("textbox", { name: UID }));
    await user.tab();

    expect(stable.mutate).not.toHaveBeenCalled();
  });

  it("saves once when Enter is followed by leaving the field", async () => {
    const user = userEvent.setup();
    renderUid();

    await user.type(screen.getByRole("textbox", { name: UID }), "9{Enter}");
    await user.tab();

    expect(stable.mutate).toHaveBeenCalledTimes(1);
  });

  it("says so when the save fails", async () => {
    const user = userEvent.setup();
    renderUid();

    await user.type(screen.getByRole("textbox", { name: UID }), "9");
    await user.tab();
    act(() => {
      stable.mutate.mock.calls[0]![0].mutation.onError();
    });

    expect(stable.notifyError).toHaveBeenCalledWith("common.error_saving_data");
  });

  it("gives the server's reason when it refuses the value", async () => {
    const user = userEvent.setup();
    renderUid();

    await user.type(screen.getByRole("textbox", { name: UID }), "9");
    await user.tab();
    act(() => {
      stable.mutate.mock.calls[0]![0].mutation.onError({
        isAxiosError: true,
        response: { data: { message: "Too long." } },
      });
    });

    expect(stable.notifyError).toHaveBeenCalledWith("Too long.");
  });

  it("says so when the value is saved", async () => {
    const user = userEvent.setup();
    renderUid();

    await user.type(screen.getByRole("textbox", { name: UID }), "9");
    await user.tab();
    stable.mutate.mock.calls[0]![0].mutation.onSuccess();

    expect(stable.notifySuccess).toHaveBeenCalledWith("common.saved_successfully");
  });

  it("takes no VAT ID longer than the 20 characters the farm's row holds", () => {
    renderUid();

    expect(screen.getByRole("textbox", { name: UID })).toHaveAttribute(
      "maxLength",
      "20",
    );
  });

  it("saves the order email under its own column, starting empty where none is stored", async () => {
    const user = userEvent.setup();
    render(
      <TenantFieldCard
        field="email_for_orders"
        label={ORDER_EMAIL}
        description="tenant.email_for_orders_desc"
      />,
    );

    const field = screen.getByRole("textbox", { name: ORDER_EMAIL });
    expect(field).toHaveValue("");
    await user.type(field, "orders@farm.test");
    await user.tab();

    expect(stable.mutate.mock.calls[0]![1]).toEqual({
      id: "tenant-1",
      data: { email_for_orders: "orders@farm.test" },
    });
  });
});
