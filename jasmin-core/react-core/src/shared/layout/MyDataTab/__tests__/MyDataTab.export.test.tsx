/**
 * "Export as JSON" on the "Meine Daten" tab downloads the full bundle from
 * the step-up export endpoint, and reports a failed download. A save in the
 * tab refreshes the page that stays mounted behind its dialog.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

const { downloadBlob, exportBundle, notify } = vi.hoisted(() => ({
  downloadBlob: vi.fn(),
  exportBundle: vi.fn(),
  notify: { error: vi.fn() },
}));

vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  gdprMyDataExportRetrieve: () => exportBundle(),
  useGdprMyDeletionStatusRetrieve: () => ({ data: deletion.status }),
}));
vi.mock("@shared/utils", () => ({ downloadBlob, notify }));
const roles = vi.hoisted(() => ({
  hasMemberRole: false,
  hasCustomerRole: false,
}));
const deletion = vi.hoisted(() => ({
  status: undefined as { state: string } | undefined,
}));
vi.mock("@shared/auth/useRoles", () => ({
  useRoles: () => ({ ...roles, isStaff: false }),
}));
const signedIn = vi.hoisted(() => ({
  user: { id: "u-1" } as Record<string, unknown>,
}));
vi.mock("@shared/contexts/AuthContext", () => ({ useAuth: () => signedIn }));
vi.mock("@hooks/index", () => ({
  useTimeFormat: () => ({ formatDateTimeWithFallback: () => "" }),
}));
vi.mock("../ConsentsSection", () => ({ default: () => null }));
vi.mock("../MemberSection", () => ({
  default: ({
    onLeave,
    onSaved,
  }: {
    onLeave?: () => void;
    onSaved: () => void;
  }) => (
    <>
      <button type="button" onClick={onLeave}>
        follow-link
      </button>
      <button type="button" onClick={onSaved}>
        save
      </button>
    </>
  ),
}));
vi.mock("../CustomerSection", () => ({
  default: ({ onSaved }: { onSaved: () => void }) => (
    <button type="button" onClick={onSaved}>
      save
    </button>
  ),
}));

import {
  getCommissioningMembersRetrieveQueryKey,
  getCommissioningMyCustomerDataRetrieveQueryKey,
  getCommissioningMyMemberDataRetrieveQueryKey,
  getCommissioningResellersRetrieveQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import MyDataTab from "../index";

function renderTab(onLeave?: () => void) {
  const queryClient = new QueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <MyDataTab onRequestDeletion={() => {}} onLeave={onLeave} />
    </QueryClientProvider>,
  );
  return queryClient;
}

beforeEach(() => {
  roles.hasMemberRole = false;
  roles.hasCustomerRole = false;
  signedIn.user = { id: "u-1" };
  deletion.status = undefined;
});

describe("MyDataTab after a save", () => {
  /** Saves the form; the query keys that were refreshed. */
  const refreshedBySave = async () => {
    const queryClient = renderTab();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    await userEvent.click(screen.getByRole("button", { name: "save" }));
    return invalidate.mock.calls.map(([filters]) => filters?.queryKey);
  };

  it("refreshes the member's own page behind the dialog", async () => {
    roles.hasMemberRole = true;
    signedIn.user = { id: "u-1", member_id: "m-1" };

    expect(await refreshedBySave()).toEqual([
      getCommissioningMyMemberDataRetrieveQueryKey(),
      getCommissioningMembersRetrieveQueryKey("m-1"),
    ]);
  });

  it("refreshes the customer's order page behind the dialog", async () => {
    roles.hasCustomerRole = true;
    signedIn.user = { id: "u-1", reseller_id: "r-1" };

    expect(await refreshedBySave()).toEqual([
      getCommissioningMyCustomerDataRetrieveQueryKey(),
      getCommissioningResellersRetrieveQueryKey("r-1"),
    ]);
  });

  it("refreshes only the form for a login without a member page", async () => {
    roles.hasMemberRole = true;
    signedIn.user = { id: "u-1", member_id: null };

    expect(await refreshedBySave()).toEqual([
      getCommissioningMyMemberDataRetrieveQueryKey(),
    ]);
  });
});

describe("MyDataTab member section", () => {
  it("tells its dialog when a member follows a link out of it", async () => {
    roles.hasMemberRole = true;
    const onLeave = vi.fn();
    renderTab(onLeave);

    await userEvent.click(screen.getByRole("button", { name: "follow-link" }));

    expect(onLeave).toHaveBeenCalledOnce();
  });
});

describe("MyDataTab deletion request", () => {
  it.each([
    ["pending_email", true],
    ["rejected", true],
    ["pending_admin", false],
  ])("in state %s can be made again: %s", (state, enabled) => {
    deletion.status = { state };
    renderTab();

    const button = screen.getByRole("button", { name: /gdpr.request_deletion/ });
    expect((button as HTMLButtonElement).disabled).toBe(!enabled);
  });
});

describe("MyDataTab export", () => {
  beforeEach(() => {
    downloadBlob.mockReset();
    exportBundle.mockReset();
    notify.error.mockReset();
  });

  it("downloads the bundle of the export endpoint", async () => {
    exportBundle.mockResolvedValue({
      billing_profile: { iban: "DE89370400440532013000" },
    });
    renderTab();

    await userEvent.click(screen.getByRole("button", { name: /gdpr.export_json/ }));

    await waitFor(() => expect(downloadBlob).toHaveBeenCalledTimes(1));
    const [blob, filename] = downloadBlob.mock.calls[0]!;
    expect(filename).toBe("my-personal-data.json");
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.readAsText(blob as Blob);
    });
    expect(text).toContain("DE89370400440532013000");
  });

  it("reports a failed export instead of downloading", async () => {
    exportBundle.mockRejectedValue(new Error("Network Error"));
    renderTab();

    await userEvent.click(screen.getByRole("button", { name: /gdpr.export_json/ }));

    await waitFor(() => expect(notify.error).toHaveBeenCalledTimes(1));
    expect(downloadBlob).not.toHaveBeenCalled();
  });
});
