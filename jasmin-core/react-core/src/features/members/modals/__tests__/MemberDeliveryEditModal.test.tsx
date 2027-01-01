/**
 * MemberDeliveryEditModal: the dialog that moves one of a member's deliveries
 * to another station day or marks a joker on it — for the office, and for the
 * member on their own page with only what they may change. The real modal and
 * its form hook render; the generated commissioning client is the mocking
 * boundary, the station days and the tenant are stubbed, and the toasts are
 * recorded.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ShareDelivery,
  Subscription,
} from "@shared/api/generated/models";

// Interpolation values are appended to the key, so a test can see them.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) => {
      if (typeof fallback === "string") return fallback;
      return fallback && typeof fallback === "object"
        ? `${key} ${JSON.stringify(fallback)}`
        : key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The tenant's settings, per test; a key not set falls back to its default.
const settings = vi.hoisted(() => ({ values: {} as Record<string, unknown> }));

const notify = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
}));
vi.mock("@shared/utils/notify", () => ({
  default: notify,
  registerAnnouncer: () => {},
  announcePolite: () => {},
}));

const saveDelivery = vi.hoisted(() =>
  vi.fn<(id: string, body: unknown) => Promise<unknown>>(),
);
const saveMemberChange = vi.hoisted(() =>
  vi.fn<(id: string, body: unknown) => Promise<unknown>>(),
);
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningShareDeliveryPartialUpdate: (id: string, body: unknown) =>
    saveDelivery(id, body),
  commissioningShareDeliveryMemberChangeCreate: (id: string, body: unknown) =>
    saveMemberChange(id, body),
}));

vi.mock("@hooks/index", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@hooks/index")>();
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key in settings.values ? settings.values[key] : defaultValue,
  });
  const stationDays = {
    deliveryStationDays: [
      { value: "sd-market", label: "Market (Tue)" },
      { value: "sd-farm", label: "Farm (Fri)" },
    ],
    loading: false,
  };
  return {
    ...actual,
    useTenant: () => tenant,
    useDateFormat: () => ({
      formatDate: (value: unknown) => (value ? `on ${String(value)}` : null),
    }),
    useDeliveryStationDays: () => stationDays,
  };
});

import MemberDeliveryEditModal from "../MemberDeliveryEditModal";

const DELIVERY = {
  id: "delivery-7",
  year: 2026,
  delivery_week: 41,
  delivery_day_number: 1,
  delivery_station_day: "sd-market",
  delivery_station_name: "Market",
  joker_taken: false,
  donation_joker_taken: false,
  amount_of_jokers: 2,
  amount_of_donation_jokers: 0,
  member_change_deadline: "2026-10-04",
  subscription: "sub-1",
} as ShareDelivery;

const SUBSCRIPTION = {
  id: "sub-1",
  jokers_taken: 1,
  amount_of_jokers: 2,
  donation_jokers_taken: 0,
  amount_of_donation_jokers: 0,
} as Subscription;

function renderModal({
  delivery = DELIVERY,
  selfService = false,
  subscription,
}: {
  delivery?: ShareDelivery;
  selfService?: boolean;
  subscription?: Subscription;
} = {}) {
  const onSuccess = vi.fn();
  const onCancel = vi.fn();
  render(
    <MemberDeliveryEditModal
      open
      delivery={delivery}
      onSuccess={onSuccess}
      onCancel={onCancel}
      selfService={selfService}
      subscription={subscription}
    />,
  );
  return { onSuccess, onCancel };
}

const dialog = () => screen.findByRole("dialog");

beforeEach(() => {
  settings.values = {};
  saveDelivery.mockReset();
  saveMemberChange.mockReset();
  notify.success.mockReset();
  notify.error.mockReset();
  notify.warning.mockReset();
});

describe("saving a delivery", () => {
  it("saves once when Save is clicked and Enter follows while it saves", async () => {
    let finish: (value: unknown) => void = () => {};
    saveDelivery.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    const user = userEvent.setup();
    const { onSuccess, onCancel } = renderModal();
    const modal = await dialog();

    const joker = within(modal).getByRole("checkbox", { name: "delivery.joker_taken" });
    await user.click(joker);
    await user.click(within(modal).getByRole("button", { name: "common.save" }));
    // Enter in the form while the save is still running.
    joker.focus();
    await user.keyboard("{Enter}");
    finish({});

    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(saveDelivery).toHaveBeenCalledTimes(1);
    expect(saveDelivery).toHaveBeenCalledWith("delivery-7", {
      delivery_station_day: "sd-market",
      apply_to_future: false,
      joker_taken: true,
    });
    expect(notify.success).toHaveBeenCalledWith(
      "members.delivery_updated_successfully",
    );
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("says from when the renewal stays at another station", async () => {
    saveDelivery.mockResolvedValue({
      renewal_kept_station: {
        valid_from: "2027-01-04",
        delivery_station_name: "Market",
        delivery_day_number: 1,
      },
    });
    const user = userEvent.setup();
    const { onSuccess } = renderModal();
    const modal = await dialog();

    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(notify.warning).toHaveBeenCalledWith(
      expect.stringMatching(
        /^members\.renewal_keeps_station .*on 2027-01-04.*Market — /,
      ),
    );
  });

  it("says nothing about a renewal that moved along", async () => {
    saveDelivery.mockResolvedValue({ renewal_kept_station: null });
    const user = userEvent.setup();
    const { onSuccess } = renderModal();
    const modal = await dialog();

    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(notify.warning).not.toHaveBeenCalled();
  });

  it("tells the office the server's reason when the save is refused", async () => {
    saveDelivery.mockRejectedValue({
      isAxiosError: true,
      response: { status: 400, data: { message: "Week is read-only." } },
    });
    const user = userEvent.setup();
    const { onSuccess } = renderModal();
    const modal = await dialog();

    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith("Week is read-only."),
    );
    expect(onSuccess).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says the delivery wasn't updated when the server gives no reason", async () => {
    saveDelivery.mockRejectedValue(new Error("Network Error"));
    const user = userEvent.setup();
    renderModal();
    const modal = await dialog();

    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith("members.delivery_update_failed"),
    );
  });
});

describe("the office's dialog", () => {
  it("keeps the station and leaves out the member's deadline and joker count", async () => {
    renderModal({ subscription: SUBSCRIPTION });
    const modal = await dialog();

    expect(within(modal).getByText("delivery.station")).toBeInTheDocument();
    expect(
      within(modal).queryByText(/members\.changes_possible_until/),
    ).not.toBeInTheDocument();
    expect(
      within(modal).queryByText(/members\.jokers_left/),
    ).not.toBeInTheDocument();
  });
});

describe("the member's own dialog", () => {
  it("says until when changes are possible", async () => {
    renderModal({ selfService: true, subscription: SUBSCRIPTION });
    const modal = await dialog();

    expect(
      within(modal).getByText(
        'members.changes_possible_until {"date":"on 2026-10-04"}',
      ),
    ).toBeInTheDocument();
  });

  it("leaves out the station while the farm allows no station changes", async () => {
    saveMemberChange.mockResolvedValue({});
    const user = userEvent.setup();
    const { onSuccess } = renderModal({
      selfService: true,
      subscription: SUBSCRIPTION,
    });
    const modal = await dialog();

    expect(within(modal).queryByText("delivery.station")).not.toBeInTheDocument();
    await user.click(
      within(modal).getByRole("checkbox", { name: "delivery.joker_taken" }),
    );
    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(saveMemberChange).toHaveBeenCalledWith("delivery-7", {
      joker_taken: true,
    });
    expect(saveDelivery).not.toHaveBeenCalled();
  });

  it("offers the station when the farm allows station changes", async () => {
    settings.values = { allows_delivery_station_change: true };
    saveMemberChange.mockResolvedValue({});
    const user = userEvent.setup();
    renderModal({ selfService: true, subscription: SUBSCRIPTION });
    const modal = await dialog();

    expect(within(modal).getByText("delivery.station")).toBeInTheDocument();
    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(saveMemberChange).toHaveBeenCalledWith("delivery-7", {
        delivery_station_day: "sd-market",
        apply_to_future: false,
        joker_taken: false,
      }),
    );
  });

  it("shows the jokers left", async () => {
    renderModal({ selfService: true, subscription: SUBSCRIPTION });
    const modal = await dialog();

    expect(
      within(modal).getByText('members.jokers_left {"left":1,"total":2}'),
    ).toBeInTheDocument();
    expect(
      within(modal).getByRole("checkbox", { name: "delivery.joker_taken" }),
    ).toBeEnabled();
  });

  it("disables the joker once all are taken, unless this delivery holds one", async () => {
    const usedUp = { ...SUBSCRIPTION, jokers_taken: 2 } as Subscription;
    renderModal({ selfService: true, subscription: usedUp });
    const modal = await dialog();

    expect(
      within(modal).getByRole("checkbox", { name: "delivery.joker_taken" }),
    ).toBeDisabled();
  });

  it("lets a member give back the joker this delivery holds", async () => {
    const usedUp = { ...SUBSCRIPTION, jokers_taken: 2 } as Subscription;
    renderModal({
      selfService: true,
      subscription: usedUp,
      delivery: { ...DELIVERY, joker_taken: true } as ShareDelivery,
    });
    const modal = await dialog();

    expect(
      within(modal).getByRole("checkbox", { name: "delivery.joker_taken" }),
    ).toBeEnabled();
  });

  it("tells the member the server's reason when a change is refused", async () => {
    saveMemberChange.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 409,
        data: { message: "Changes to this delivery were possible until …" },
      },
    });
    const user = userEvent.setup();
    renderModal({ selfService: true, subscription: SUBSCRIPTION });
    const modal = await dialog();

    await user.click(within(modal).getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith(
        "Changes to this delivery were possible until …",
      ),
    );
  });
});
