/**
 * The "Meine Daten" consents list: a consent replaced by a newer signature is
 * labelled as such rather than as a withdrawal, and "view text" opens the
 * document in the language the member consented in, which can differ from
 * the page's.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "en", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/contexts/LocaleContext", () => ({
  useLocale: () => ({ language: "en" }),
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({
    formatDateWithFallback: (value?: string | null) => value ?? "—",
  }),
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "u-1", member_id: "m-1" } }),
}));

const myDataMock = vi.hoisted(() => ({
  consents: [] as unknown[] | undefined,
  isError: false,
  refetch: vi.fn(),
}));
vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  useGdprMyDataRetrieve: () => ({
    data: myDataMock.consents && { consents: myDataMock.consents },
    isError: myDataMock.isError,
    refetch: myDataMock.refetch,
  }),
  getGdprMyDataRetrieveQueryKey: () => ["my-data"],
}));

const currentDocumentMock = vi.hoisted(() => vi.fn());
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningConsentDocumentsCurrentRetrieve: (...args: unknown[]) =>
    currentDocumentMock(...args),
  // A revoke succeeds at once.
  useCommissioningConsentsRevokeCreate: (options: {
    mutation: { onSuccess: () => void };
  }) => ({
    mutate: () => options.mutation.onSuccess(),
    isPending: false,
  }),
  getCommissioningConsentsListQueryKey: () => ["consents"],
  getCommissioningMembersRetrieveQueryKey: (id: string) => ["member", id],
}));

import ConsentsSection from "../ConsentsSection";

function renderSection(
  consents: unknown[] | undefined,
  body = "Mandatstext",
  isError = false,
) {
  myDataMock.consents = consents;
  myDataMock.isError = isError;
  currentDocumentMock.mockReset().mockReturnValue({
    data: { title: "SEPA-Lastschriftmandat", body, version: "v1" },
    isLoading: false,
    error: null,
  });
  const queryClient = new QueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <ConsentsSection />
    </QueryClientProvider>,
  );
  return queryClient;
}

const SUPERSEDED = {
  id: "consent-old",
  kind: "sepa",
  document_version: "v1",
  document_locale: "de",
  consented_at: "2026-03-01T10:00:00Z",
  ip_address: null,
  user_agent: "",
  revoked_at: "2026-03-02T10:00:00Z",
  revoked_reason: "superseded",
};

describe("ConsentsSection", () => {
  it("says there are no consents once the server answers with none", () => {
    renderSection([]);

    expect(screen.getByText("gdpr.no_consents")).toBeInTheDocument();
  });

  it("doesn't say there are no consents while they load", () => {
    renderSection(undefined);

    expect(screen.queryByText("gdpr.no_consents")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("common.loading");
  });

  it("says that loading failed, with a retry, instead of no consents", () => {
    renderSection(undefined, undefined, true);

    expect(screen.queryByText("gdpr.no_consents")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(myDataMock.refetch).toHaveBeenCalledOnce();
  });

  it("refreshes the member's own page after a withdrawal", () => {
    const queryClient = renderSection([
      {
        ...SUPERSEDED,
        revoked_at: null,
        revoked_reason: "",
        can_be_revoked: true,
      },
    ]);
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    fireEvent.click(screen.getByRole("button", { name: /consent\.revoke/ }));
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "consent.revoke",
      }),
    );

    expect(invalidate.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([
      ["my-data"],
      ["consents"],
      ["member", "m-1"],
    ]);
  });

  it("labels a superseded consent as replaced and a withdrawal as revoked", () => {
    renderSection([
      SUPERSEDED,
      {
        ...SUPERSEDED,
        id: "consent-withdrawn",
        revoked_at: "2026-03-05T10:00:00Z",
        revoked_reason: "moved away",
      },
    ]);

    expect(screen.getByText(/gdpr\.consent_superseded_at/)).toHaveTextContent(
      "gdpr.consent_superseded_at: 2026-03-02T10:00:00Z",
    );
    expect(screen.getByText(/gdpr\.consent_revoked_at/)).toHaveTextContent(
      "gdpr.consent_revoked_at: 2026-03-05T10:00:00Z",
    );
  });

  it("opens the text in the language the member consented in", () => {
    renderSection([{ ...SUPERSEDED, revoked_at: null, revoked_reason: "" }]);

    fireEvent.click(screen.getByText("gdpr.view_consent_text"));

    // The page is in English; the member consented to the German text.
    expect(currentDocumentMock).toHaveBeenCalledWith(
      { kind: "sepa", locale: "de" },
      expect.anything(),
    );
  });

  it("shows the text formatted, and only its formatting", () => {
    renderSection(
      [{ ...SUPERSEDED, revoked_at: null, revoked_reason: "" }],
      "<p>Der Hof darf <strong>abbuchen</strong>.</p><img src=x onerror=alert(1)><script>alert(1)</script>",
    );

    fireEvent.click(screen.getByText("gdpr.view_consent_text"));

    const formatted = screen.getByText("abbuchen");
    expect(formatted.tagName).toBe("STRONG");
    expect(formatted.closest("[lang]")).toHaveAttribute("lang", "de");
    const dialog = screen.getByRole("dialog");
    expect(dialog).not.toHaveTextContent("<p>");
    expect(dialog.querySelector("img, script")).toBeNull();
  });

  it.each([
    [true, 1],
    [false, 0],
  ])(
    "offers revoking an active consent only where the server allows it (can_be_revoked=%s)",
    (canBeRevoked, buttons) => {
      renderSection([
        {
          ...SUPERSEDED,
          revoked_at: null,
          revoked_reason: "",
          can_be_revoked: canBeRevoked,
        },
      ]);

      expect(
        screen.queryAllByRole("button", { name: /consent\.revoke/ }),
      ).toHaveLength(buttons);
    },
  );
});
