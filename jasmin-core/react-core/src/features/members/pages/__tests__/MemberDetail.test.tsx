// MemberDetail is a heavy page that orchestrates many subcomponents and 4 API
// calls. We mock every subcomponent and modal so the test stays focused on
// what THIS page actually owns: the route param wiring, the API calls, the
// loading/not-found branches, and the PATCH + cache-invalidation on edit.

import { describe, expect, it, vi, beforeEach } from "vitest";
import { http, HttpResponse } from "msw";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dayjs from "dayjs";

import { axe } from "@/test/axe";
import { server } from "@/test/msw/server";
import { profileRenders, flushMicrotasks } from "@/test/profileRenders";

// ── Mocks ────────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (k: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : k,
    i18n: { changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// Whether the tenant's onboarding mode is on, per test.
const onboardingState = vi.hoisted(() => ({ onboardingMode: false }));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  // Build once so the returned object is reference-stable across
  // renders — matters for any downstream useCallback/useMemo deps.
  const tenant = makeUseTenantMock();
  return {
    useTenant: () => tenant,
    useShareTypes: () => ({ shareTypes: [] }),
    useLogoShape: () => ({ logoShape: "circle", logoAspectRatio: 1 }),
    useDateFormat: () => ({
      formatDate: (v: unknown) => (v ? String(v) : null),
      mobileDateFormat: "DD.MM.",
    }),
    useShareTypeVariationSizeOptions: () => ({
      getShareTypeVariationSizeLabel: (size: string) => size,
    }),
    useOnboardingMode: () => onboardingState.onboardingMode,
    // ``MemberDataProtectionCard`` hides itself where the deployment has no
    // data-protection actions; this page runs in one that has them.
    useCapability: () => true,
    // ``MemberConsentsCard`` (a child of MemberDetail) calls
    // ``useTimeFormat().formatDateTimeWithFallback`` to render the
    // ``consented_at`` / ``revoked_at`` timestamps. We stub it
    // identity-like — the tests in this file don't care about the
    // formatted string itself.
    useTimeFormat: () => ({
      timeFormat: "HH:mm",
      formatTime: (v: unknown) => (v ? String(v) : null),
      formatTimeWithFallback: (v: unknown, fallback = "-") =>
        v ? String(v) : fallback,
      formatDateTime: (v: unknown) => (v ? String(v) : null),
      formatDateTimeWithFallback: (v: unknown, fallback = "-") =>
        v ? String(v) : fallback,
    }),
  };
});

const logoutMock = vi.fn();
// The logged-in user; ``useRoles`` reads its roles. No user means no roles.
const authState = vi.hoisted(() => ({
  user: null as { roles: string[]; member_id?: string } | null,
}));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ logout: logoutMock, user: authState.user }),
}));

// Stub every child component & modal — we don't test their internals here.
vi.mock("@features/members/components/ActiveSubscriptionsCard", () => ({
  // The "+ new subscription" button lives in this card.
  default: ({
    onNewSubscription,
    loadState,
  }: {
    onNewSubscription?: () => void;
    loadState: string;
  }) => (
    <div data-testid="active-subscriptions-card" data-load-state={loadState}>
      <button
        type="button"
        data-testid="active-subscriptions-new-btn"
        onClick={() => onNewSubscription?.()}
      >
        open new subscription
      </button>
    </div>
  ),
}));
// The props the deliveries card received on its last render.
const deliveriesCard = vi.hoisted(() => ({
  lastProps: null as Record<string, unknown> | null,
}));
vi.mock("@features/members/components/DeliveriesCard", () => ({
  default: (props: Record<string, unknown>) => {
    deliveriesCard.lastProps = props;
    return <div data-testid="deliveries-card" />;
  },
}));
vi.mock("@features/members/components/MemberAtAGlance", () => ({
  default: ({
    subscriptionsLoadState,
    deliveriesLoadState,
  }: {
    subscriptionsLoadState: string;
    deliveriesLoadState: string;
  }) => (
    <div
      data-testid="at-a-glance"
      data-load-states={`${subscriptionsLoadState} ${deliveriesLoadState}`}
    />
  ),
}));

vi.mock("@features/abos/modals/NewSubscriptionModal", () => ({
  default: ({ open }: { open: boolean }) =>
    open ? <div data-testid="new-subscription-modal" /> : null,
}));
vi.mock("@features/members/components/PaymentsCard", () => ({
  default: () => <div data-testid="payments-card" />,
}));
vi.mock("@features/members/components/CoopSharesCard", () => ({
  default: () => <div data-testid="coop-shares-card" />,
}));

// MemberDetail renders only the delivery modal + coop-shares modal; member
// editing lives in the top-right UserMenu → "Meine Daten".
// The props the office coop shares modal received on its last render.
const coopSharesModal = vi.hoisted(() => ({
  lastProps: null as Record<string, unknown> | null,
}));
// What the cancellation modal calls once the membership is cancelled.
const cancelModal = vi.hoisted(() => ({
  onCancelled: null as (() => void) | null,
}));

vi.mock("@features/members/modals", () => ({
  MemberDeliveryEditModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="delivery-edit-modal" /> : null,
  CoopSharesModal: (props: { open: boolean }) => {
    coopSharesModal.lastProps = props;
    return props.open ? <div data-testid="coop-shares-modal" /> : null;
  },
  MemberCoopSharesModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="member-coop-shares-modal" /> : null,
  CancelMembershipModal: ({
    open,
    onCancelled,
  }: {
    open: boolean;
    onCancelled: () => void;
  }) => {
    cancelModal.onCancelled = onCancelled;
    return open ? <div data-testid="cancel-membership-modal" /> : null;
  },
}));

// ── Imports under test ───────────────────────────────────────────────────────

import { todayApiDate } from "@shared/utils/apiDate";
import MemberDetail from "../MemberDetail";

// ── Fixtures ─────────────────────────────────────────────────────────────────

const MEMBER_ID = "member-42";

const baseMember = {
  id: MEMBER_ID,
  first_name: "Alice",
  last_name: "Acres",
  email: "alice@example.com",
};

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

// The member's name, as the page's heading; the contact card names them too.
const findName = () =>
  screen.findByRole("heading", { level: 1, name: "Alice Acres" });

function renderPage(client = makeQueryClient()) {
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[`/members/${MEMBER_ID}`]}>
          <Routes>
            <Route path="/members/:id" element={<MemberDetail />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

beforeEach(() => {
  logoutMock.mockReset();
  coopSharesModal.lastProps = null;
  deliveriesCard.lastProps = null;
  onboardingState.onboardingMode = false;
  authState.user = null;
  // MemberConsentsCard (mounted inside MemberDetail) lists consents on
  // mount. Default to an empty list so every test doesn't have to
  // re-register the handler. Tests that exercise consent UI explicitly
  // can still override via ``server.use``.
  server.use(
    http.get("/api/commissioning/consents/", () => HttpResponse.json([])),
    // MemberDetail fetches delivery-exception periods to tag subscription rows
    // (once there's a subscription). Default to an empty list.
    http.get("/api/commissioning/delivery_exception_periods/", () =>
      HttpResponse.json([]),
    ),
    // The weeks a delivery pause takes out of the member's deliveries.
    http.get("/api/commissioning/share_delivery/exception_gaps/", () =>
      HttpResponse.json([]),
    ),
  );
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("MemberDetail (integration)", () => {
  it("renders the member's name + email and all major child cards once data loads", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();

    expect(await findName()).toBeInTheDocument();
    // In the header and on the contact card.
    expect(screen.getAllByText("alice@example.com")).toHaveLength(2);
    expect(screen.getByTestId("at-a-glance")).toBeInTheDocument();
    expect(screen.getByTestId("deliveries-card")).toBeInTheDocument();
    expect(screen.getByTestId("active-subscriptions-card")).toBeInTheDocument();
    expect(screen.getByTestId("payments-card")).toBeInTheDocument();
    expect(screen.getByTestId("coop-shares-card")).toBeInTheDocument();
    expect(screen.getByText("members.contact")).toBeInTheDocument();
    expect(screen.getByText("members.further_details")).toBeInTheDocument();
  });

  it("shows an active member's state, number and entry date in the header", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({
          ...baseMember,
          admin_confirmed: true,
          member_number: 142,
          entry_date: "2023-04-01",
        }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.getByText("members.membership_status.active"),
    ).toBeInTheDocument();
    expect(screen.getByText("gdpr.member_number")).toBeInTheDocument();
    expect(screen.getByText("142")).toBeInTheDocument();
    expect(screen.getByText("members.member_since")).toBeInTheDocument();
    expect(screen.getByText("2023-04-01")).toBeInTheDocument();
  });

  it("names the end of a cancelled membership, and leaves out the facts it lacks", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({
          ...baseMember,
          admin_confirmed: true,
          cancelled_effective_at: "2026-12-31",
        }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.getByText("members.membership_status.member_until"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("members.membership_status.active"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("gdpr.member_number")).not.toBeInTheDocument();
    expect(screen.queryByText("members.member_since")).not.toBeInTheDocument();
  });

  it("lists a subscription awaiting confirmation as an open item", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({ ...baseMember, admin_confirmed: true }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () =>
        HttpResponse.json([
          {
            id: "pending",
            admin_confirmed: false,
            valid_from: "2099-01-04",
            share_type_name: "Fruit",
            share_type_variation_size: "S",
          },
        ]),
      ),
    );

    renderPage();
    await findName();

    expect(
      await screen.findByRole("region", { name: "members.open_items.label" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("members.open_items.awaiting_confirmation"),
    ).toBeInTheDocument();
  });

  it("shows no open items when nothing is open", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({ ...baseMember, admin_confirmed: true }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.queryByRole("region", { name: "members.open_items.label" }),
    ).not.toBeInTheDocument();
  });

  it("has no axe violations once the member has loaded", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    const { container, client } = renderPage();
    await findName();
    // The further details load the consents for their summary.
    await waitFor(() => expect(client.isFetching()).toBe(0));

    expect(await axe(container)).toHaveNoViolations();
  });

  it("passes the member's entry and exit dates to the coop shares modal", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({
          ...baseMember,
          entry_date: "2019-04-01",
          cancelled_effective_at: "2024-12-31",
        }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(coopSharesModal.lastProps).toMatchObject({
      memberEntryDate: "2019-04-01",
      memberCancelledEffectiveAt: "2024-12-31",
    });
  });

  it("shows the 'member not found' branch + go-back button when the API returns 404", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({ detail: "not found" }, { status: 404 }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();

    expect(
      await screen.findByText("members.member_not_found"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "common.go_back" }),
    ).toBeInTheDocument();
  });

  it("shows a failed load as such, and loads the member on retry", async () => {
    let memberCalls = 0;
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () => {
        memberCalls += 1;
        return memberCalls === 1
          ? HttpResponse.json(
              { code: "server_error", message: "boom" },
              { status: 500 },
            )
          : HttpResponse.json(baseMember);
      }),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();

    expect(
      await screen.findByText("table.load_failed_title"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("members.member_not_found"),
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    expect(await findName()).toBeInTheDocument();
  });

  it("tells the cards that the subscriptions failed to load, and loads them on retry", async () => {
    let subscriptionCalls = 0;
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => {
        subscriptionCalls += 1;
        return subscriptionCalls === 1
          ? HttpResponse.json(
              { code: "server_error", message: "boom" },
              { status: 500 },
            )
          : HttpResponse.json([]);
      }),
    );

    renderPage();
    await findName();

    const subscriptionsCard = screen.getByTestId("active-subscriptions-card");
    const atAGlance = screen.getByTestId("at-a-glance");
    await waitFor(() =>
      expect(subscriptionsCard).toHaveAttribute("data-load-state", "failed"),
    );
    // Without the subscriptions no delivery counts as the member's.
    expect(deliveriesCard.lastProps?.loadState).toBe("failed");
    expect(atAGlance).toHaveAttribute("data-load-states", "failed failed");

    (deliveriesCard.lastProps!.onRetry as () => void)();

    await waitFor(() =>
      expect(atAGlance).toHaveAttribute("data-load-states", "loaded loaded"),
    );
    expect(subscriptionsCard).toHaveAttribute("data-load-state", "loaded");
    expect(deliveriesCard.lastProps?.loadState).toBe("loaded");
  });

  it("keeps the subscriptions when only next year's deliveries fail to load", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", ({ request }) =>
        new URL(request.url).searchParams.get("year") === String(dayjs().isoWeekYear() + 1)
          ? HttpResponse.json(
              { code: "server_error", message: "boom" },
              { status: 500 },
            )
          : HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    await waitFor(() =>
      expect(screen.getByTestId("at-a-glance")).toHaveAttribute(
        "data-load-states",
        "loaded failed",
      ),
    );
  });
});

describe("MemberDetail (integration) requests, actions and views", () => {
  it("calls share_delivery + abos with the member id from the route", async () => {
    const seen: { url: string }[] = [];
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", ({ request }) => {
        seen.push({ url: request.url });
        return HttpResponse.json([]);
      }),
      http.get("/api/commissioning/abos/", ({ request }) => {
        seen.push({ url: request.url });
        return HttpResponse.json([]);
      }),
    );

    renderPage();
    await findName();

    const shareDeliveryCall = seen.find((c) =>
      c.url.includes("/share_delivery/"),
    );
    const abosCall = seen.find((c) => c.url.includes("/abos/"));
    expect(shareDeliveryCall).toBeDefined();
    expect(abosCall).toBeDefined();
    expect(new URL(shareDeliveryCall!.url).searchParams.get("member")).toBe(
      MEMBER_ID,
    );
    expect(new URL(abosCall!.url).searchParams.get("member")).toBe(MEMBER_ID);
    // Trial subscriptions are the member's too.
    expect(new URL(abosCall!.url).searchParams.has("is_trial")).toBe(false);
    // A declined or expired waiting-list offer isn't.
    expect(
      new URL(abosCall!.url).searchParams.get(
        "waiting_list_offer_declined_or_expired",
      ),
    ).toBe("false");
  });

  // Member editing lives in the top-right ``UserMenu`` → "Meine Daten", not
  // on this header, so account-level affordances are consistent across the app.
  it("does NOT render an inline Edit button on the member header", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.queryByRole("button", { name: /members\.edit_member/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("member-edit-modal")).not.toBeInTheDocument();
  });

  // Logout lives in the top-right user dropdown, not on the MemberDetail
  // header, so the logout affordance is consistent across the app.
  it("does NOT render an inline Logout button on the member header", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.queryByRole("button", { name: /common\.logout/ }),
    ).not.toBeInTheDocument();
    expect(logoutMock).not.toHaveBeenCalled();
  });

  it("shows only the deliveries of confirmed subscriptions that haven't ended", async () => {
    const today = todayApiDate();
    const past = "2020-01-01";
    const future = "2099-01-01";
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json(
          ["s1", "s2", "s3", "s4", "s5", "s6"].map((subscription) => ({
            id: `delivery-${subscription}`,
            subscription,
          })),
        ),
      ),
      http.get("/api/commissioning/abos/", () =>
        HttpResponse.json([
          {
            id: "s1",
            admin_confirmed: true,
            valid_from: past,
            valid_until: today,
          },
          {
            id: "s2",
            admin_confirmed: false,
            valid_from: past,
            valid_until: future,
          },
          { id: "s3", admin_confirmed: true, valid_from: future },
          { id: "s4", admin_confirmed: true, valid_from: past },
          {
            id: "s5",
            admin_confirmed: true,
            valid_from: past,
            valid_until: "2020-12-27",
          },
          // Ended early by the member's exit, which leaves valid_until alone.
          {
            id: "s6",
            admin_confirmed: true,
            valid_from: past,
            valid_until: future,
            cancelled_effective_at: "2020-12-27",
          },
        ]),
      ),
    );

    renderPage();
    await findName();

    // The next year's deliveries are fetched too, so an id can come twice.
    await waitFor(() => {
      const shown = deliveriesCard.lastProps?.shareDeliveries as {
        subscription: string;
      }[];
      expect(new Set(shown.map((delivery) => delivery.subscription))).toEqual(
        new Set(["s1", "s3", "s4"]),
      );
    });
  });

  it("opens the New Subscription modal from the active-subscriptions card callback", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    const user = userEvent.setup();
    expect(
      screen.queryByTestId("new-subscription-modal"),
    ).not.toBeInTheDocument();
    await user.click(screen.getByTestId("active-subscriptions-new-btn"));
    expect(
      await screen.findByTestId("new-subscription-modal"),
    ).toBeInTheDocument();
  });

  // Render-loop smoke test — MemberDetail orchestrates ~7 child cards and 3
  // queries. A healthy mount commits roughly 4-12 times (initial + each
  // query state transition + memo settling). 80 is a generous ceiling that
  // still catches a real runaway loop (1000+ commits is the classic
  // setState-in-render bug).
  it("does not re-render in a loop on initial mount (Profiler smoke test)", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    const profiler = profileRenders();
    const client = makeQueryClient();

    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[`/members/${MEMBER_ID}`]}>
          <Routes>
            <Route
              path="/members/:id"
              element={profiler.wrap(<MemberDetail />, "member-detail")}
            />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await findName();
    await waitFor(() => expect(client.isFetching()).toBe(0));
    await flushMicrotasks(50);

    // Healthy baseline: ~5 commits. Bound is loose so legitimate refactors
    // don't trip it — a real loop would be in the thousands.
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  describe("the member's own page", () => {
    beforeEach(() => {
      authState.user = { roles: ["member"], member_id: MEMBER_ID };
    });

    it("offers the membership cancellation and says where contact details change", async () => {
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({ ...baseMember, admin_confirmed: true }),
        ),
        http.get("/api/commissioning/share_delivery/", () =>
          HttpResponse.json([]),
        ),
        http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      );

      renderPage();
      await findName();

      expect(
        screen.getByText("members.cancel_membership_self_button"),
      ).toBeInTheDocument();
      expect(
        screen.getByText("members.contact_change_hint"),
      ).toBeInTheDocument();
    });

    it("offers the delivery edit only where the member may change something", async () => {
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({ ...baseMember, admin_confirmed: true }),
        ),
        http.get("/api/commissioning/share_delivery/", () =>
          HttpResponse.json([]),
        ),
        http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      );

      renderPage();
      await findName();

      const canEditDelivery = deliveriesCard.lastProps?.canEditDelivery as (
        delivery: object,
      ) => boolean;
      expect(typeof canEditDelivery).toBe("function");
      // Past its deadline a delivery offers no edit.
      expect(canEditDelivery({ member_change_deadline: "2000-01-01" })).toBe(
        false,
      );
    });

    it("reloads the member, their own data and their subscriptions after the cancellation", async () => {
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({ ...baseMember, admin_confirmed: true }),
        ),
        http.get("/api/commissioning/share_delivery/", () =>
          HttpResponse.json([]),
        ),
        http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      );
      const { client } = renderPage();
      const invalidate = vi.spyOn(client, "invalidateQueries");
      await findName();

      cancelModal.onCancelled!();

      for (const queryKey of [
        [`/api/commissioning/members/${MEMBER_ID}/`],
        ["/api/commissioning/my_member_data/"],
        ["/api/commissioning/abos/"],
      ]) {
        expect(invalidate).toHaveBeenCalledWith({ queryKey });
      }
    });

    it("offers no cancellation once the membership is cancelled", async () => {
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({
            ...baseMember,
            admin_confirmed: true,
            cancelled_at: "2026-10-01T10:00:00Z",
          }),
        ),
        http.get("/api/commissioning/share_delivery/", () =>
          HttpResponse.json([]),
        ),
        http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      );

      renderPage();
      await findName();

      expect(
        screen.queryByText("members.cancel_membership_self_button"),
      ).not.toBeInTheDocument();
    });
  });

  it("shows the office neither the cancellation nor the self-service hint", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json({ ...baseMember, admin_confirmed: true }),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
    );

    renderPage();
    await findName();

    expect(
      screen.queryByText("members.cancel_membership_self_button"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("members.contact_change_hint"),
    ).not.toBeInTheDocument();
    // The office edits every coming delivery, as before.
    expect(deliveriesCard.lastProps?.canEditDelivery).toBeUndefined();
  });

  it("reloads the charges after an opt-in, since the backend re-plans them", async () => {
    server.use(
      http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
        HttpResponse.json(baseMember),
      ),
      http.get("/api/commissioning/share_delivery/", () =>
        HttpResponse.json([]),
      ),
      http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      http.post("/api/commissioning/share_delivery/d-1/toggle_optin/", () =>
        HttpResponse.json({ id: "d-1" }),
      ),
    );
    const { client } = renderPage();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    await screen.findByTestId("deliveries-card");

    const toggle = deliveriesCard.lastProps!.onToggleOptin as (
      delivery: { id: string },
      optIn: boolean,
    ) => void;
    toggle({ id: "d-1" }, true);

    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({
        queryKey: ["/api/payments/charge_schedules/"],
      }),
    );
  });

  describe("pending application page", () => {
    beforeEach(() => {
      // The applicant on their own page.
      authState.user = { roles: ["member"], member_id: MEMBER_ID };
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({ ...baseMember, admin_confirmed: false }),
        ),
        http.get("/api/commissioning/share_delivery/", () =>
          HttpResponse.json([]),
        ),
        http.get("/api/commissioning/abos/", () => HttpResponse.json([])),
      );
    });

    it("says an email follows the approval while onboarding mode is off", async () => {
      renderPage();

      // German first; the English line follows once its bundle has loaded.
      await waitFor(() =>
        expect(
          screen.getAllByText("members.application_pending_subtitle"),
        ).toHaveLength(2),
      );
      expect(
        screen.queryByText("members.application_pending_subtitle_no_email"),
      ).not.toBeInTheDocument();
    });

    it("promises no email while onboarding mode is on", async () => {
      onboardingState.onboardingMode = true;

      renderPage();

      await waitFor(() =>
        expect(
          screen.getAllByText("members.application_pending_subtitle_no_email"),
        ).toHaveLength(2),
      );
      expect(
        screen.queryByText("members.application_pending_subtitle"),
      ).not.toBeInTheDocument();
    });

    it("gives a rejected applicant the reason, without the office's label", async () => {
      server.use(
        http.get(`/api/commissioning/members/${MEMBER_ID}/`, () =>
          HttpResponse.json({
            ...baseMember,
            admin_confirmed: false,
            admin_rejected_at: "2026-12-01T10:00:00Z",
            admin_rejection_reason: "Keine Plätze frei",
          }),
        ),
      );

      renderPage();

      await waitFor(() =>
        expect(
          screen.getAllByText("members.application_rejected_reason"),
        ).toHaveLength(2),
      );
      expect(
        screen.queryByText(/members\.reject_reason_label/),
      ).not.toBeInTheDocument();
    });
  });
});
