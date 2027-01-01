/**
 * MemberCoopSharesModal: the member's own cooperative-share subscription. The
 * generated client is real and answered by MSW. The farm publishes in German
 * and the app runs in English.
 */
import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ConsentDocument,
  MyDataCoopShare,
} from "@shared/api/generated/models";
import { server } from "@/test/msw/server";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { total?: string }) =>
      options?.total ? `${key} ${options.total}` : key,
    i18n: { language: "en", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const farm = vi.hoisted(() => ({ language: "de" }));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenant: {
      get tenant_language() {
        return farm.language;
      },
    },
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "value_one_coop_share" ? "50" : defaultValue,
  });
  return { useTenant: () => tenant };
});

import MemberCoopSharesModal from "../MemberCoopSharesModal";

const CONTRACT: ConsentDocument = {
  id: "contract-de",
  kind: "coop_contract",
  version: "2026-01",
  locale: "de",
  title: "Zeichnungsvertrag",
  valid_from: "2026-01-05",
  valid_until: null,
  body: "<p>Text des Zeichnungsvertrags</p>",
  body_sha256: "abc",
  created_at: "2026-01-02T08:00:00Z",
  can_be_deleted: false,
};

const HELD: MyDataCoopShare = {
  id: "share-held",
  amount_of_coop_shares: "1234.00",
  value_one_coop_share: 1,
  due_date: null,
  paid_at: "2026-02-02",
  admin_confirmed: true,
  admin_confirmed_at: "2026-02-01T08:00:00Z",
  cancelled_at: null,
};

/** The bodies of the subscription requests sent. */
let subscribed: unknown[];

/** Answers the dialog's requests for a farm with these documents. */
function serve(documents: ConsentDocument[], shares: MyDataCoopShare[] = []) {
  server.use(
    http.get("/api/commissioning/my_member_data/", () =>
      HttpResponse.json({ coop_shares: shares }),
    ),
    http.get("/api/commissioning/consent_documents/", () =>
      HttpResponse.json(documents),
    ),
    http.get("/api/commissioning/consent_documents/current/", ({ request }) => {
      const locale = new URL(request.url).searchParams.get("locale");
      const document = documents.find((entry) => entry.locale === locale);
      return document
        ? HttpResponse.json(document)
        : HttpResponse.json(
            { code: "consent.document_not_found", message: "No document." },
            { status: 404 },
          );
    }),
    http.post(
      "/api/commissioning/my_coop_shares/subscribe/",
      async ({ request }) => {
        subscribed.push(await request.json());
        return HttpResponse.json({ ...HELD, id: "share-new" }, { status: 201 });
      },
    ),
  );
}

/** ``appToast`` stands for the app-wide toast of a failed query or mutation. */
function renderModal() {
  const appToast = vi.fn();
  const onClose = vi.fn();
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (!query.meta?.silent) appToast(error);
      },
    }),
    mutationCache: new MutationCache({
      onError: (error, _variables, _context, mutation) => {
        if (!mutation.meta?.silent) appToast(error);
      },
    }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemberCoopSharesModal open onClose={onClose} memberId="member-1" />
    </QueryClientProvider>,
  );
  return { appToast, onClose };
}

const submitButton = () =>
  screen.getByRole("button", { name: "members.subscribe_coop_shares" });
const enterAmount = (amount: string) =>
  userEvent.type(
    screen.getByLabelText("members.coop_subscribe_amount_label"),
    amount,
  );
/** The figure shown under this title, together with the title. */
const statistic = (title: string) =>
  screen.getByText(title).closest(".ant-statistic");

describe("MemberCoopSharesModal", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 6, 15, 10, 0));
    subscribed = [];
    farm.language = "de";
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("asks for agreement to a contract that exists only in the farm's language", async () => {
    serve([CONTRACT]);
    const { appToast, onClose } = renderModal();

    expect(
      await screen.findByText("Text des Zeichnungsvertrags"),
    ).toBeInTheDocument();
    await enterAmount("2");
    expect(submitButton()).toBeDisabled();

    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(submitButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(subscribed).toEqual([
      { amount_of_coop_shares: "2", agreed_to_contract: true },
    ]);
    expect(appToast).not.toHaveBeenCalled();
  });

  it("shows a contract that is in neither the member's nor the farm's language", async () => {
    farm.language = "en";
    serve([CONTRACT]);
    const { onClose } = renderModal();

    expect(
      await screen.findByText("Text des Zeichnungsvertrags"),
    ).toBeInTheDocument();
    await enterAmount("2");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(submitButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(subscribed).toEqual([
      { amount_of_coop_shares: "2", agreed_to_contract: true },
    ]);
  });

  it("opens without an error and subscribes on a farm without a contract", async () => {
    serve([]);
    const { appToast, onClose } = renderModal();

    await enterAmount("2");
    await waitFor(() => expect(submitButton()).toBeEnabled());
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.click(submitButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(subscribed).toEqual([
      { amount_of_coop_shares: "2", agreed_to_contract: false },
    ]);
    expect(appToast).not.toHaveBeenCalled();
  });

  it("takes no subscription before it knows whether there is a contract", async () => {
    serve([]);
    let answer = () => {};
    const held = new Promise<void>((resolve) => {
      answer = resolve;
    });
    server.use(
      http.get("/api/commissioning/consent_documents/", async () => {
        await held;
        return HttpResponse.json([]);
      }),
    );
    renderModal();

    await enterAmount("2");
    expect(submitButton()).toBeDisabled();

    answer();
    await waitFor(() => expect(submitButton()).toBeEnabled());
  });

  it("shows the confirmed holdings in the farm's number format", async () => {
    serve(
      [],
      [
        HELD,
        {
          ...HELD,
          id: "share-pending",
          amount_of_coop_shares: "7.00",
          admin_confirmed: false,
          admin_confirmed_at: null,
        },
        {
          ...HELD,
          id: "share-cancelled",
          amount_of_coop_shares: "9.00",
          cancelled_at: "2026-03-02T08:00:00Z",
        },
      ],
    );
    renderModal();

    await waitFor(() =>
      expect(statistic("members.coop_shares_total_value")).toHaveTextContent(
        /1\.234,00 €$/,
      ),
    );
    expect(statistic("members.shares_current_total")).toHaveTextContent(
      /1\.234$/,
    );

    // Two more at today's 50 € each.
    await enterAmount("2");
    expect(
      await screen.findByText(
        "members.coop_subscribe_new_total 1.236 — 1.334,00 €",
      ),
    ).toBeInTheDocument();
  });

  it("names no total while the holdings don't load, and still subscribes", async () => {
    serve([], [HELD]);
    let fails = true;
    server.use(
      http.get("/api/commissioning/my_member_data/", () =>
        fails
          ? HttpResponse.json({ code: "error", message: "Boom." }, { status: 502 })
          : HttpResponse.json({ coop_shares: [HELD] }),
      ),
    );
    const { onClose } = renderModal();

    expect(
      await screen.findByText("table.load_failed_title"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("members.shares_current_total"),
    ).not.toBeInTheDocument();
    await enterAmount("2");
    expect(
      screen.queryByText(/members\.coop_subscribe_new_total/),
    ).not.toBeInTheDocument();

    // A retry that works brings the totals.
    fails = false;
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(
      await screen.findByText(/members\.coop_subscribe_new_total 1\.236/),
    ).toBeInTheDocument();

    await waitFor(() => expect(submitButton()).toBeEnabled());
    await userEvent.click(submitButton());
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it("shows a refusal in the dialog only", async () => {
    serve([]);
    server.use(
      http.post("/api/commissioning/my_coop_shares/subscribe/", () =>
        HttpResponse.json(
          { code: "validation_error", message: "At most ten shares." },
          { status: 400 },
        ),
      ),
    );
    const { appToast, onClose } = renderModal();

    await enterAmount("20");
    await waitFor(() => expect(submitButton()).toBeEnabled());
    await userEvent.click(submitButton());

    expect(await screen.findByText("At most ten shares.")).toBeInTheDocument();
    expect(appToast).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});
