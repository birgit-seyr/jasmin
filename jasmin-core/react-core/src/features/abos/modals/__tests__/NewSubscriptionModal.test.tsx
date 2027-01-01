/**
 * Solidarity-pricing gating test for ``NewSubscriptionModal``.
 *
 * The modal lets a MEMBER set their own ``price_per_delivery`` only when the
 * tenant has ``allows_solidarity_pricing`` on; otherwise the field is disabled
 * and the price is NOT sent (the backend forces the reference price). The OFFICE
 * path always sends the price (and office can always override it). A refactor
 * of the ``selfService && !allowsSolidarity`` condition (or the spread-when-on
 * payload) could silently let a member submit a custom price with solidarity
 * off. These tests pin the user-visible gate.
 *
 * Boundary mocked: every ``@hooks/index`` hook (the modal's data layer),
 * ``useRoles`` / ``useMemberSelfService`` (member vs office), the two
 * generated create fns, ``notify``, ``getErrorMessage`` and the tenant that
 * ``NumberInput`` reads its number format from. AntD ``InputNumber`` (under
 * ``NumberInput``) and ``DatePicker`` are stubbed to plain controlled inputs
 * (jsdom-friendly + lets us read the ``disabled`` / ``min`` / ``precision``
 * props directly); the real AntD ``Form`` / ``Modal`` run unmocked.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dayjs from "dayjs";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// ── Roles: member vs office, swappable per test ────────────────────────────
const rolesMock = vi.fn();
vi.mock("@shared/auth", () => ({
  useRoles: () => rolesMock(),
  // ``isMemberOnly`` in a test's roles stands for a member subscribing for
  // themselves.
  useMemberSelfService: () => Boolean(rolesMock()?.isMemberOnly),
}));

// ── Generated create fns (the boundary under assertion) ────────────────────
const subscribeCreateMock = vi.fn();
const abosCreateMock = vi.fn();
// Published subscription-contract documents. Empty by default → the consent
// block is not shown and doesn't gate the save.
const consentDocuments = vi.hoisted(() => ({ list: [] as unknown[] }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningMySubscriptionsSubscribeCreate: (...args: unknown[]) =>
    subscribeCreateMock(...args),
  commissioningAbosCreate: (...args: unknown[]) => abosCreateMock(...args),
  useCommissioningDeliveryExceptionPeriodsList: () => ({ data: [] }),
  useCommissioningConsentDocumentsList: () => ({
    data: consentDocuments.list,
    isLoading: false,
  }),
}));

// SEPA gate: stub the setup modal + return a ready mandate by default so the
// save flow isn't blocked (the modal has its own suite). The stub records the
// props it is handed — whether the office can reach the mandate-replacement
// opt-in from here rests entirely on the ``officeMode`` flag passed down.
const sepaModal = vi.hoisted(() => ({
  lastProps: undefined as { officeMode?: boolean; open?: boolean } | undefined,
}));
vi.mock("@features/members/modals/SepaSetupModal", () => ({
  default: (props: { officeMode?: boolean; open?: boolean }) => {
    sepaModal.lastProps = props;
    return null;
  },
}));
const billing = vi.hoisted(() => ({
  profiles: undefined as { is_sepa_ready: boolean }[] | undefined,
  failed: false,
  refetch: vi.fn(),
}));
vi.mock(
  "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles",
  () => ({
    usePaymentsBillingProfilesList: () => ({
      data: billing.profiles,
      isError: billing.failed,
      refetch: billing.refetch,
    }),
  }),
);

const notifySuccessMock = vi.fn();
const notifyErrorMock = vi.fn();
vi.mock("@shared/utils", () => ({
  notify: {
    success: (...a: unknown[]) => notifySuccessMock(...a),
    error: (...a: unknown[]) => notifyErrorMock(...a),
  },
  filterVariationsForTrial: (
    variations: { allowed_for_trial_subscription?: boolean | null }[],
    isTrial: boolean,
  ) =>
    isTrial
      ? variations.filter((v) => v.allowed_for_trial_subscription !== false)
      : variations,
}));
vi.mock("@shared/utils/apiError", () => ({
  getErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

// NumberInput reads the tenant's number format straight from useTenant.
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

// ── Tenant settings toggle ─────────────────────────────────────────────────
const getSettingMock = vi.fn();

// The options the modal passes to ``useSubscriptionTerm`` on its last render,
// and whether the tenant offers trial subscriptions.
const subscriptionTerm = vi.hoisted(() => ({
  lastOptions: undefined as { allowPastStart?: boolean } | undefined,
  allowsTrial: false,
}));

// ── Data hooks ──────────────────────────────────────────────────────────────
// One variation carrying a reference price + an explicit solidarity floor; the
// "min" assertion checks the floor is preferred over the reference.
const VARIATION = {
  value: "stv-1",
  label: "Gemüse M",
  share_type: "st-1",
  share_type_name: "Gemüse",
  size: "M",
  sort_order: 0,
  valid_from: "2026-01-05",
  active_price_per_delivery: "10.00",
  active_solidarity_min_price_per_delivery: "7.00",
  // Trial pair — only read when the subscription is a trial, so these leave the
  // regular-mode assertions untouched.
  active_price_per_delivery_if_trial: "6.00",
  active_solidarity_min_price_per_delivery_if_trial: "5.00",
  size_name: "",
};
/** The variation the picker offers; a test may give its size a name. */
let offered = VARIATION;

const STATION_A = { value: "dsd-1", label: "Station A", capacity: null };
/** The station days the API answers with; a test may add an inactive one. */
let stationDays: Record<string, unknown>[] = [STATION_A];

vi.mock("@hooks/index", () => ({
  useShareTypes: () => ({
    shareTypes: [{ id: "st-1", value: "st-1", delivery_cycle: null }],
  }),
  useAllShareTypeVariations: () => ({ shareTypeVariations: [offered] }),
  usePaymentCycles: () => ({
    paymentCycles: [{ value: "cycle-1", label: "Monatlich" }],
  }),
  useDeliveryStationDays: () => ({
    deliveryStationDays: stationDays,
    loading: false,
  }),
  useCurrency: () => ({
    currencySymbol: "€",
    formatCurrency: (v: number | null | undefined) =>
      v == null ? "" : `${Number(v).toFixed(2)} €`,
  }),
  useDateFormat: () => ({
    dateFormat: "DD.MM.YYYY",
    formatDate: (d: dayjs.Dayjs) => d.format("DD.MM.YYYY"),
    formatDateForAPI: (d: dayjs.Dayjs | null) =>
      d ? d.format("YYYY-MM-DD") : null,
  }),
  useShareTypeVariationSizeOptions: () => ({
    getShareTypeVariationSizeLabel: (s: string, sizeName?: string | null) =>
      sizeName || s,
  }),
  useTenant: () => ({ getSetting: getSettingMock }),
  useSubscriptionTerm: (options?: { allowPastStart?: boolean }) => {
    subscriptionTerm.lastOptions = options;
    return {
      allowsTrial: subscriptionTerm.allowsTrial,
      endOfSeason: false,
      endAfterOneYear: false,
      computeValidUntil: () => null,
      isValidUntilAuto: () => false,
      // The earliest sellable start — the modal reads this for the default
      // pricing date (before valid_from is picked). A fixed future Monday.
      earliestValidFrom: dayjs().startOf("isoWeek").add(2, "week"),
      // Permit any Monday on/after a fixed past date so the test's chosen
      // valid_from validates regardless of when the suite runs.
      disabledValidFromDate: (current: unknown) =>
        !!current && (current as dayjs.Dayjs).day() !== 1,
    };
  },
}));

// ── AntD InputNumber / DatePicker stubs ────────────────────────────────────
// Plain controlled inputs so the real AntD Form drives them, the
// ``disabled``/``min``/``max``/``precision`` props are readable from the DOM, and
// value coercion to ``number``/``Dayjs`` matches what the modal expects out of
// each field. NumberInput hands its ref on, so the number stub takes one.
vi.mock("antd", async (importOriginal) => {
  const actual = await importOriginal<typeof import("antd")>();
  const StubInputNumber = ({
    value,
    onChange,
    disabled,
    min,
    max,
    precision,
    id,
    ref,
  }: {
    value?: number;
    onChange?: (v: number | null) => void;
    disabled?: boolean;
    min?: number;
    max?: number;
    precision?: number;
    id?: string;
    ref?: React.Ref<HTMLInputElement>;
  }) => (
    <input
      ref={ref}
      // ``id`` is injected by AntD Form.Item from the field ``name`` — both the
      // quantity + price fields render this stub, so tests target by id.
      id={id}
      data-disabled={String(Boolean(disabled))}
      data-min={String(min)}
      data-max={String(max)}
      data-precision={String(precision)}
      disabled={disabled}
      value={value ?? ""}
      onChange={(e) =>
        onChange?.(e.target.value === "" ? null : Number(e.target.value))
      }
    />
  );
  const StubDatePicker = ({
    value,
    onChange,
    id,
  }: {
    value?: dayjs.Dayjs | null;
    onChange?: (d: dayjs.Dayjs | null) => void;
    id?: string;
  }) => (
    <input
      id={id}
      value={value ? value.format("YYYY-MM-DD") : ""}
      onChange={(e) =>
        onChange?.(e.target.value ? dayjs(e.target.value) : null)
      }
    />
  );
  return { ...actual, InputNumber: StubInputNumber, DatePicker: StubDatePicker };
});

import type { Subscription } from "@shared/api/generated/models";
import NewSubscriptionModal from "../NewSubscriptionModal";

// Both the quantity + price fields render the stubbed InputNumber, and both
// valid_from + valid_until render the stubbed DatePicker. AntD Form.Item wires
// the field ``name`` onto the input ``id``, so target by id.
function field(id: string): HTMLInputElement {
  const el = document.getElementById(id) as HTMLInputElement | null;
  if (!el) throw new Error(`field #${id} not found`);
  return el;
}
const priceField = () => field("price_per_delivery");
const validFromField = () => field("valid_from");

// A future Monday — a valid valid_from by the (relaxed) term rule.
const futureMonday = dayjs()
  .startOf("isoWeek")
  .add(4, "week")
  .format("YYYY-MM-DD");

function renderModal(
  props: Partial<React.ComponentProps<typeof NewSubscriptionModal>> = {},
) {
  const onSuccess = vi.fn();
  const onCancel = vi.fn();
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={client}>
      <NewSubscriptionModal
        open
        memberId="m-1"
        onCancel={onCancel}
        onSuccess={onSuccess}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onSuccess, onCancel };
}

/** Pick the only variation card → advances to the details form. The size
 *  label "M" appears twice inside the card (placeholder + strong text); click
 *  the enclosing ``.ant-card`` (which carries the onClick) of the first. */
function selectVariation() {
  const label = screen.getAllByText("M")[0]!;
  const card = label.closest(".ant-card");
  if (!card) throw new Error("variation card not found");
  fireEvent.click(card);
}

/** Fill the required date + (optional) price fields so validateFields passes.
 *  Station + payment-cycle selects are driven separately in each test. */
function fillRequiredFields(price?: string) {
  fireEvent.change(validFromField(), { target: { value: futureMonday } });
  // No auto-fill term rule (isValidUntilAuto === false) → valid_until is
  // editable and required (the backend rejects open-ended subs), so it must be
  // set for validateFields to pass. A Sunday exactly one year out.
  fireEvent.change(field("valid_until"), {
    target: {
      value: dayjs(futureMonday)
        .add(52, "week")
        .subtract(1, "day")
        .format("YYYY-MM-DD"),
    },
  });
  if (price !== undefined) {
    fireEvent.change(priceField(), { target: { value: price } });
  }
}

beforeEach(() => {
  offered = VARIATION;
  stationDays = [STATION_A];
  rolesMock.mockReset();
  getSettingMock.mockReset();
  consentDocuments.list = [];
  sepaModal.lastProps = undefined;
  billing.profiles = [{ is_sepa_ready: true }];
  billing.failed = false;
  billing.refetch.mockReset().mockResolvedValue(undefined);
  subscriptionTerm.lastOptions = undefined;
  subscriptionTerm.allowsTrial = false;
  subscribeCreateMock.mockReset().mockResolvedValue(undefined);
  abosCreateMock.mockReset().mockResolvedValue(undefined);
  notifySuccessMock.mockReset();
  notifyErrorMock.mockReset();
});

describe("NewSubscriptionModal — solidarity price gating", () => {
  it("member + solidarity ON: price field enabled, min is the solidarity floor", () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? true : fb,
    );

    renderModal();
    selectVariation();

    const priceInput = priceField();
    expect(priceInput).toHaveAttribute("data-disabled", "false");
    // floor (7.00) wins over the reference (10.00).
    expect(priceInput).toHaveAttribute("data-min", "7");
  });

  it("member + solidarity OFF: price field disabled", () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? false : fb,
    );

    renderModal();
    selectVariation();

    const priceInput = priceField();
    expect(priceInput).toHaveAttribute("data-disabled", "true");
    // No solidarity floor → min falls back to 0.
    expect(priceInput).toHaveAttribute("data-min", "0");
  });

  it("member + solidarity ON: sends price_per_delivery as a string", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? true : fb,
    );

    renderModal();
    selectVariation();
    fillRequiredFields("8");
    // Station + payment cycle selects — set via the form items' comboboxes.
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    // Only one allowed payment cycle → auto-seeded into a fixed (disabled)
    // field, so there's nothing to pick here.

    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(subscribeCreateMock).toHaveBeenCalledTimes(1));
    const payload = subscribeCreateMock.mock.calls[0]![0];
    expect(payload.price_per_delivery).toBe("8");
    expect(typeof payload.price_per_delivery).toBe("string");
    expect(abosCreateMock).not.toHaveBeenCalled();
  });

  it("member + solidarity OFF: omits price_per_delivery from the payload", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? false : fb,
    );

    renderModal();
    selectVariation();
    // The variation select pre-fills the price (10.00) so the disabled+required
    // field still validates; we don't touch it.
    fillRequiredFields();
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    // Only one allowed payment cycle → auto-seeded into a fixed (disabled)
    // field, so there's nothing to pick here.

    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(subscribeCreateMock).toHaveBeenCalledTimes(1));
    const payload = subscribeCreateMock.mock.calls[0]![0];
    expect("price_per_delivery" in payload).toBe(false);
  });

  it("office path: price field enabled and always sent, regardless of toggle", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    // Solidarity OFF — office can still override + always sends the price.
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? false : fb,
    );

    renderModal();
    selectVariation();

    const priceInput = priceField();
    // Office is never the member-only branch → field stays enabled.
    expect(priceInput).toHaveAttribute("data-disabled", "false");

    fillRequiredFields("12");
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    // Only one allowed payment cycle → auto-seeded into a fixed (disabled)
    // field, so there's nothing to pick here.

    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(abosCreateMock).toHaveBeenCalledTimes(1));
    const payload = abosCreateMock.mock.calls[0]![0];
    expect(payload.price_per_delivery).toBe("12");
    expect(subscribeCreateMock).not.toHaveBeenCalled();
  });

  it("trial: price min is the TRIAL solidarity floor, not the regular one", () => {
    // Public trial registration (``forceTrial``) with solidarity ON. The price
    // field's min must be the TRIAL floor (5.00), not the regular floor (7.00) —
    // proving the modal reads ``active_solidarity_min_price_per_delivery_if_trial``
    // when the subscription is a trial. Regular mode still asserts 7 above.
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((k: string, fb?: unknown) =>
      k === "allows_solidarity_pricing" ? true : fb,
    );

    renderModal({ mode: "public", forceTrial: true, onIntent: vi.fn() });
    selectVariation();

    const priceInput = priceField();
    expect(priceInput).toHaveAttribute("data-disabled", "false");
    expect(priceInput).toHaveAttribute("data-min", "5");
  });
});

describe("NewSubscriptionModal — inactive stations", () => {
  const INACTIVE_LABEL = "Station B — abos.station_inactive_tag";

  beforeEach(() => {
    stationDays = [
      { ...STATION_A, delivery_station_is_active: true },
      {
        value: "dsd-2",
        label: "Station B",
        capacity: null,
        delivery_station_is_active: false,
      },
    ];
    getSettingMock.mockImplementation((_key: string, fallback?: unknown) => fallback);
  });

  it.each([
    ["a member", true, {}],
    ["a visitor", false, { mode: "public", onIntent: vi.fn() }],
  ] as const)("%s isn't offered one", async (_who, isMemberOnly, props) => {
    rolesMock.mockReturnValue({ isMemberOnly });
    renderModal(props);
    selectVariation();

    fireEvent.mouseDown(screen.getByText("delivery.select_station"));

    expect(await screen.findByText("Station A")).toBeInTheDocument();
    expect(screen.queryByText(/Station B/)).not.toBeInTheDocument();
  });

  it("the office can pick one and is warned about it", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    renderModal();
    selectVariation();
    fillRequiredFields();

    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText(INACTIVE_LABEL));

    expect(await screen.findByText("abos.station_inactive_notice")).toBeInTheDocument();
    fireEvent.click(screen.getByText("common.save"));
    await waitFor(() => expect(abosCreateMock).toHaveBeenCalledTimes(1));
    expect(abosCreateMock.mock.calls[0]![0]).toMatchObject({
      default_delivery_station_day: "dsd-2",
    });
  });

  it("the office reads no warning at an active station", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    renderModal();
    selectVariation();

    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));

    expect(screen.queryByText("abos.station_inactive_notice")).not.toBeInTheDocument();
  });
});

describe("NewSubscriptionModal — the only payment cycle", () => {
  it("is filled in again for a share picked after going back", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);

    renderModal();
    selectVariation();
    fireEvent.click(screen.getByRole("button", { name: "common.back" }));
    selectVariation();
    fillRequiredFields("12");
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(abosCreateMock).toHaveBeenCalledTimes(1));
    expect(abosCreateMock).toHaveBeenCalledWith(
      expect.objectContaining({ payment_cycle: "cycle-1" }),
    );
  });
});

describe("NewSubscriptionModal — quantity", () => {
  it("takes a whole number of shares", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);

    renderModal();
    selectVariation();

    expect(field("quantity")).toHaveAttribute("data-precision", "0");
  });

  it.each([
    ["a member's own request", true, {}],
    ["the public registration", false, { mode: "public", onIntent: vi.fn() }],
  ] as const)("%s takes at most five shares and says so", (_who, isMemberOnly, props) => {
    rolesMock.mockReturnValue({ isMemberOnly });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);

    renderModal(props);
    selectVariation();

    expect(field("quantity")).toHaveAttribute("data-max", "5");
    expect(screen.getByText("abos.quantity_limit_hint")).toBeInTheDocument();
  });

  it("the office has no maximum", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);

    renderModal();
    selectVariation();

    expect(field("quantity")).toHaveAttribute("data-max", "undefined");
    expect(screen.queryByText("abos.quantity_limit_hint")).not.toBeInTheDocument();
  });
});

describe("NewSubscriptionModal — size names", () => {
  it.each([
    ["Family box", "Family box", ""],
    ["", "M", "M"],
  ])("names the size %j on the card and in the title as %j", (sizeName, shown, onTile) => {
    offered = { ...VARIATION, size_name: sizeName, label: `Gemüse ${shown}` };
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);

    renderModal();
    const title = screen.getByText(shown, { selector: "strong" });
    const card = title.closest(".ant-card")!;
    // Only a size code fits the colored tile beside the title.
    expect(card.querySelector(".new-subscription-card-placeholder")!.textContent).toBe(onTile);
    fireEvent.click(card);

    expect(document.querySelector(".ant-modal-title")).toHaveTextContent(
      `Gemüse ${shown}`,
    );
  });
});

describe("NewSubscriptionModal — sizes the member already has", () => {
  const running = {
    id: "sub-1",
    share_type_variation: "stv-1",
    quantity: 1,
    admin_confirmed: true,
    valid_from: "2020-01-06",
    valid_until: "2099-12-27",
  } as unknown as Subscription;

  beforeEach(() => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);
  });

  it("marks the size of a running subscription", () => {
    renderModal({ subscriptions: [running] });

    expect(screen.getByText("1×")).toBeInTheDocument();
  });

  it("leaves out a subscription an exit ended before its own end", () => {
    renderModal({
      subscriptions: [{ ...running, cancelled_effective_at: "2020-12-27" }],
    });

    expect(screen.queryByText("1×")).not.toBeInTheDocument();
  });
});

describe("NewSubscriptionModal — trial choice", () => {
  const kind = (name: "regular" | "trial") =>
    screen.getByRole("radio", { name: `abos.kind_${name}` });

  beforeEach(() => {
    subscriptionTerm.allowsTrial = true;
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);
  });

  // The stubbed callbacks keep the dialog open, so what it starts with the next
  // time shows right away.
  it("starts with a regular subscription again after cancelling", () => {
    const { onCancel } = renderModal();
    fireEvent.click(kind("trial"));
    expect(kind("trial")).toBeChecked();
    selectVariation();

    fireEvent.click(screen.getByText("common.cancel"));

    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(kind("regular")).toBeChecked();
  });

  it("starts with a regular subscription again after a trial was created", async () => {
    const { onSuccess } = renderModal();
    fireEvent.click(kind("trial"));
    selectVariation();
    fillRequiredFields("12");
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(abosCreateMock).toHaveBeenCalledWith(
      expect.objectContaining({ is_trial: true }),
    );
    await waitFor(() => expect(kind("regular")).toBeChecked());
  });

  it("keeps the choice when going back to the sizes", () => {
    renderModal();
    fireEvent.click(kind("trial"));
    selectVariation();
    fireEvent.click(screen.getByRole("button", { name: "common.back" }));

    expect(kind("trial")).toBeChecked();
  });
});

describe("NewSubscriptionModal — onboarding-mode start date", () => {
  const onboardingSetting = (on: boolean) => (key: string, fallback?: unknown) =>
    key === "onboarding_mode" ? on : fallback;

  it("office + onboarding mode on: any Monday may be the start", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation(onboardingSetting(true));

    renderModal();

    expect(subscriptionTerm.lastOptions).toEqual({ allowPastStart: true });
  });

  it("office + onboarding mode off: the lead time applies", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation(onboardingSetting(false));

    renderModal();

    expect(subscriptionTerm.lastOptions).toEqual({ allowPastStart: false });
  });

  it("member self-service keeps the lead time while onboarding mode is on", () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation(onboardingSetting(true));

    renderModal();

    expect(subscriptionTerm.lastOptions).toEqual({ allowPastStart: false });
  });

  it("public registration keeps the lead time while onboarding mode is on", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation(onboardingSetting(true));

    renderModal({ mode: "public", forceTrial: true, onIntent: vi.fn() });

    expect(subscriptionTerm.lastOptions).toEqual({ allowPastStart: false });
  });
});

/**
 * The SEPA setup modal reached from this modal's "mandate missing" warning is
 * the same component the member page uses, and its office-only affordances —
 * the opt-in that issues a new mandate for a changed bank account — appear only
 * when it is told it is being driven by the office. Without that flag an office
 * user editing a member whose mandate has already been collected against lands
 * on a locked IBAN with no way forward.
 */
describe("NewSubscriptionModal — SEPA setup hand-off", () => {
  const noSettings = (_key: string, fallback?: unknown) => fallback;

  it("office: hands the SEPA modal the office flag", () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation(noSettings);

    renderModal();

    expect(sepaModal.lastProps?.officeMode).toBe(true);
  });

  it("member self-service: the SEPA modal stays in member mode", () => {
    rolesMock.mockReturnValue({ isMemberOnly: true });
    getSettingMock.mockImplementation(noSettings);

    renderModal();

    expect(sepaModal.lastProps?.officeMode).toBe(false);
  });
});

describe("NewSubscriptionModal — what is known about the mandate", () => {
  const MISSING = "abos.sepa_mandate_missing";
  const saveButton = () => screen.getByText("common.save").closest("button");

  beforeEach(() => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);
  });

  it("loading: no warning, and nothing to save yet", () => {
    billing.profiles = undefined;
    renderModal();
    selectVariation();

    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
  });

  it("failed to load: says so and tries again, without sending anyone to the setup", () => {
    billing.profiles = undefined;
    billing.failed = true;
    renderModal();
    selectVariation();

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    expect(saveButton()).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(billing.refetch).toHaveBeenCalledTimes(1);
    expect(sepaModal.lastProps?.open).toBe(false);
  });

  it("missing: warns and opens the setup", () => {
    billing.profiles = [];
    renderModal();
    selectVariation();

    expect(screen.getByText(MISSING)).toBeInTheDocument();
    expect(saveButton()).toBeEnabled();

    fireEvent.click(
      screen.getByRole("button", { name: "abos.set_up_sepa_mandate" }),
    );
    expect(sepaModal.lastProps?.open).toBe(true);
  });

  it("public registration: needs no mandate, so its missing profiles block nothing", () => {
    billing.profiles = undefined;
    renderModal({ memberId: undefined, mode: "public", onIntent: vi.fn() });
    selectVariation();

    expect(saveButton()).toBeEnabled();
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
  });
});

describe("NewSubscriptionModal — subscription contract", () => {
  it("office path: sends the accepted contract with the subscription", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);
    consentDocuments.list = [
      {
        id: "contract-1",
        kind: "subscription_contract",
        title: "Abo-Vertrag",
        valid_from: "2020-01-06",
        valid_until: null,
      },
    ];

    renderModal();
    selectVariation();
    fillRequiredFields("12");
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));
    fireEvent.click(screen.getByText("abos.accept_subscription_contract"));

    fireEvent.click(screen.getByText("common.save"));

    await waitFor(() => expect(abosCreateMock).toHaveBeenCalledTimes(1));
    expect(abosCreateMock.mock.calls[0]![0].subscription_contract_document).toBe(
      "contract-1",
    );
  });

  it("keeps save disabled until the contract is accepted", async () => {
    rolesMock.mockReturnValue({ isMemberOnly: false });
    getSettingMock.mockImplementation((_k: string, fb?: unknown) => fb);
    consentDocuments.list = [
      {
        id: "contract-1",
        kind: "subscription_contract",
        title: "Abo-Vertrag",
        valid_from: "2020-01-06",
        valid_until: null,
      },
    ];

    renderModal();
    selectVariation();
    fillRequiredFields("12");
    fireEvent.mouseDown(screen.getByText("delivery.select_station"));
    fireEvent.click(await screen.findByText("Station A"));

    const save = screen.getByText("common.save").closest("button");
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByText("abos.accept_subscription_contract"));
    expect(save).toBeEnabled();
    expect(abosCreateMock).not.toHaveBeenCalled();
  });
});
