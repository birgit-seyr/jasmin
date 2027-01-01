/**
 * ``MemberConsentsList`` loads only the member's own consent records, and
 * tells a consent replaced by a newer signature apart from a withdrawal:
 * re-signing the SEPA mandate closes the earlier consent with the
 * ``superseded`` reason, and that row must not read as "revoked".
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useTimeFormat: () => ({
    formatDateTimeWithFallback: (value?: string | null) => value ?? "—",
  }),
}));

const consentsMock = vi.hoisted(() => ({
  records: [] as unknown[] | undefined,
  error: null as Error | null,
  refetch: vi.fn(),
  params: undefined as unknown,
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningConsentsList: (params: unknown) => {
    consentsMock.params = params;
    return {
      data: consentsMock.records,
      isLoading: false,
      error: consentsMock.error,
      isError: consentsMock.error !== null,
      refetch: consentsMock.refetch,
    };
  },
  useCommissioningConsentsRevokeCreate: () => ({
    mutate: vi.fn(),
    isPending: false,
  }),
  getCommissioningConsentsListQueryKey: () => ["consents"],
  getCommissioningMembersRetrieveQueryKey: () => ["member"],
}));

vi.mock("@shared/consent/downloadConsentPdf", () => ({
  downloadConsentPdf: vi.fn(),
}));

import MemberConsentsList from "../MemberConsentsList";

const MEMBER_ID = "member-1";
const SEPA_DOCUMENT = { kind: "sepa", title: "SEPA-Mandat", version: "v1" };

function renderCard(
  records: unknown[] | undefined,
  error: Error | null = null,
) {
  consentsMock.records = records;
  consentsMock.error = error;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemberConsentsList memberId={MEMBER_ID} />
    </QueryClientProvider>,
  );
}

describe("MemberConsentsList", () => {
  it("asks the server for this member's consents only", () => {
    renderCard([]);

    expect(consentsMock.params).toEqual({ member: MEMBER_ID });
  });

  it("says that loading failed, with a retry, while it has no consents", async () => {
    renderCard(undefined, new Error("boom"));

    expect(screen.getByText("consent.load_error")).toBeInTheDocument();
    expect(screen.queryByText("consent.empty")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(consentsMock.refetch).toHaveBeenCalledOnce();
  });

  it("keeps the consents it has when a refetch fails", () => {
    renderCard(
      [
        {
          id: "consent-active",
          member: MEMBER_ID,
          is_active: true,
          consented_at: "2026-03-01T10:00:00Z",
          revoked_at: null,
          revoked_reason: "",
          document: SEPA_DOCUMENT,
        },
      ],
      new Error("boom"),
    );

    expect(screen.getByText("SEPA-Mandat")).toBeInTheDocument();
    expect(screen.queryByText("consent.load_error")).not.toBeInTheDocument();
  });

  it("labels a superseded consent as replaced, and a withdrawal as revoked with its reason", () => {
    renderCard([
      {
        id: "consent-old",
        member: MEMBER_ID,
        is_active: false,
        consented_at: "2026-03-01T10:00:00Z",
        revoked_at: "2026-03-02T10:00:00Z",
        revoked_reason: "superseded",
        document: SEPA_DOCUMENT,
      },
      {
        id: "consent-withdrawn",
        member: MEMBER_ID,
        is_active: false,
        consented_at: "2026-03-02T10:00:00Z",
        revoked_at: "2026-03-05T10:00:00Z",
        revoked_reason: "moved away",
        document: SEPA_DOCUMENT,
      },
    ]);

    expect(screen.getByText(/consent\.superseded_at/)).toHaveTextContent(
      "consent.superseded_at: 2026-03-02T10:00:00Z",
    );
    expect(screen.getByText(/consent\.revoked_at/)).toHaveTextContent(
      "consent.revoked_at: 2026-03-05T10:00:00Z — moved away",
    );
    // The token itself is never shown as a reason.
    expect(screen.queryByText(/— superseded/)).toBeNull();
  });

  it.each([
    [true, 1],
    [false, 0],
  ])(
    "offers revoking an active consent only where the server allows it (can_be_revoked=%s)",
    (canBeRevoked, buttons) => {
      renderCard([
        {
          id: "consent-active",
          member: MEMBER_ID,
          is_active: true,
          can_be_revoked: canBeRevoked,
          consented_at: "2026-03-01T10:00:00Z",
          revoked_at: null,
          revoked_reason: "",
          document: SEPA_DOCUMENT,
        },
      ]);

      expect(
        screen.queryAllByRole("button", { name: /consent\.revoke/ }),
      ).toHaveLength(buttons);
    },
  );
});
