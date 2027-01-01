/**
 * "Export as JSON" on the "Meine Daten" tab downloads the full bundle from
 * the step-up export endpoint, and reports a failed download.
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
const roles = vi.hoisted(() => ({ hasMemberRole: false }));
const deletion = vi.hoisted(() => ({
  status: undefined as { state: string } | undefined,
}));
vi.mock("@shared/auth/useRoles", () => ({
  useRoles: () => ({
    hasMemberRole: roles.hasMemberRole,
    hasCustomerRole: false,
    isStaff: false,
  }),
}));
vi.mock("@hooks/index", () => ({
  useTimeFormat: () => ({ formatDateTimeWithFallback: () => "" }),
}));
vi.mock("../ConsentsSection", () => ({ default: () => null }));
vi.mock("../MemberSection", () => ({
  default: ({ onLeave }: { onLeave?: () => void }) => (
    <button type="button" onClick={onLeave}>
      follow-link
    </button>
  ),
}));

import MyDataTab from "../index";

function renderTab(onLeave?: () => void) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MyDataTab onRequestDeletion={() => {}} onLeave={onLeave} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  roles.hasMemberRole = false;
  deletion.status = undefined;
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
