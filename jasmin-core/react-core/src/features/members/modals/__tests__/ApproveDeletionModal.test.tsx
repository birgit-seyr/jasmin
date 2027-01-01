/**
 * ``ApproveDeletionModal``: the dry-run preview the office reads before an
 * approval erases for good. The happy path through the inbox is covered in
 * ``PendingDeletionsTable.test.tsx``; this file holds the modal's own states.
 *
 * Boundary mocked: the generated preview query hook.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  AdminPendingDeletion,
  DeletionPreview,
} from "@shared/api/generated/models";
import deGdpr from "@shared/i18n/locales/de/gdpr.json";
import enGdpr from "@shared/i18n/locales/en/gdpr.json";

const state = vi.hoisted(() => ({
  preview: undefined as unknown,
  isLoading: false,
  isError: false,
  error: null as unknown,
  calls: [] as { requestId: string; enabled: boolean }[],
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) => {
      if (options && "subject" in options) return `${key}:${String(options.subject)}`;
      if (options && "rows" in options) return `${key}:${String(options.rows)}`;
      if (options && "count" in options) return `${key}:${String(options.count)}`;
      return key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  useGdprAdminPendingDeletionsPreviewRetrieve: (
    requestId: string,
    options: { query: { enabled: boolean } },
  ) => {
    state.calls.push({ requestId, enabled: options.query.enabled });
    return {
      data: options.query.enabled ? state.preview : undefined,
      isLoading: state.isLoading,
      isError: state.isError,
      error: state.error,
    };
  },
}));

import ApproveDeletionModal from "../ApproveDeletionModal";

const request: AdminPendingDeletion = {
  id: "r1",
  requested_email: "",
  subject_label: "Paula Paper (#1042)",
  member_id: "MeMbEr000001",
  reseller_id: null,
  channel: "letter",
  requested_at: "2026-10-01T10:00:00Z",
  due_on: "2026-11-01",
  email_confirmed_at: null,
  current_user_email: null,
  blockers: [],
  blocker_codes: [],
};

function preview(overrides: Partial<DeletionPreview> = {}): DeletionPreview {
  return {
    user_id: "u1",
    user_email: "paula@example.com",
    persona: "member",
    has_member: true,
    has_reseller: false,
    can_anonymize_now: true,
    retention_blocks: [],
    retention_block_codes: [],
    model_count: 0,
    field_count: 0,
    models: [],
    side_channels: [],
    contact_kept_for_station: false,
    ...overrides,
  } as DeletionPreview;
}

function renderModal(
  props: Partial<Parameters<typeof ApproveDeletionModal>[0]> = {},
) {
  const onApprove = vi.fn();
  const onCancel = vi.fn();
  render(
    <ApproveDeletionModal
      request={request}
      approving={false}
      onApprove={onApprove}
      onCancel={onCancel}
      {...props}
    />,
  );
  return { onApprove, onCancel };
}

function approveButton() {
  return within(screen.getByRole("dialog"))
    .getByText("gdpr.preview.approve")
    .closest("button");
}

beforeEach(() => {
  state.preview = undefined;
  state.isLoading = false;
  state.isError = false;
  state.error = null;
  state.calls = [];
});

describe("ApproveDeletionModal", () => {
  it("stays closed and loads no preview without a request", () => {
    renderModal({ request: null });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(state.calls.every((call) => !call.enabled)).toBe(true);
  });

  it("hands the request on when the office approves", async () => {
    state.preview = preview();
    const { onApprove } = renderModal();

    expect(screen.getByText("gdpr.preview.intro:Paula Paper (#1042)")).toBeInTheDocument();
    await userEvent.click(approveButton()!);

    expect(onApprove).toHaveBeenCalledWith(request);
    expect(state.calls.at(-1)).toEqual({ requestId: "r1", enabled: true });
  });

  it("can't approve while the preview is still loading", () => {
    state.isLoading = true;
    renderModal();

    expect(approveButton()).toBeDisabled();
  });

  it("says the preview failed and can't approve without it", () => {
    state.isError = true;
    renderModal();

    expect(screen.getByText("gdpr.preview.load_error")).toBeInTheDocument();
    expect(approveButton()).toBeDisabled();
  });

  it("shows why the server refused the preview and can't approve", () => {
    state.isError = true;
    state.error = {
      isAxiosError: true,
      response: {
        status: 403,
        // No entry in errors.json, so the server's own message shows.
        data: { code: "gdpr.unlisted_refusal", message: "Only an admin may." },
      },
    };
    renderModal();

    expect(screen.getByText("Only an admin may.")).toBeInTheDocument();
    expect(screen.queryByText("gdpr.preview.load_error")).not.toBeInTheDocument();
    expect(approveButton()).toBeDisabled();
  });

  it("shows an unknown record and target as the server names them", () => {
    state.preview = preview({
      models: [
        {
          model: "staff.Employee",
          row_count: 2,
          scrubbed_fields: [
            { field: "phone", action: "pii_immediate", becomes: "" },
          ],
        },
        {
          model: "commissioning.Subscription",
          row_count: 3,
          scrubbed_fields: [{ field: "note", action: "tombstone", becomes: "" }],
        },
      ],
      side_channels: [
        { target: "new_channel", description: "Cached exports are removed." },
        { target: "axes", description: "server text" },
      ],
    } as Partial<DeletionPreview>);
    renderModal();

    expect(screen.getByText("staff.Employee")).toBeInTheDocument();
    expect(screen.getByText("gdpr.preview.model.subscription")).toBeInTheDocument();
    expect(screen.getByText(/gdpr\.preview\.rows:2/)).toHaveTextContent("phone");
    expect(screen.getByText("Cached exports are removed.")).toBeInTheDocument();
    expect(screen.getByText("gdpr.preview.side_channel.axes")).toBeInTheDocument();
    expect(screen.queryByText("server text")).not.toBeInTheDocument();
  });

  it.each([
    ["ShareDelivery", "share_delivery"],
    ["TheoreticalPurchase", "planned_purchase"],
    ["AdditionalTheoreticalHarvest", "additional_harvest"],
    ["AdditionalTheoreticalPurchase", "additional_purchase"],
    ["AdditionalTheoreticalWashAmount", "additional_washing"],
    ["AdditionalTheoreticalCleanAmount", "additional_cleaning"],
    ["Harvest", "harvest"],
    ["Purchase", "purchase"],
    ["MovementShareArticle", "stock_movement"],
  ] as const)(
    "names the %s rows whose note goes with a member or reseller",
    (modelName, labelKey) => {
      state.preview = preview({
        models: [
          {
            model: `commissioning.${modelName}`,
            row_count: 4,
            scrubbed_fields: [
              { field: "note", action: "pii_immediate", becomes: "" },
            ],
          },
        ],
      } as Partial<DeletionPreview>);
      renderModal();

      expect(
        screen.getByText(`gdpr.preview.model.${labelKey}`),
      ).toBeInTheDocument();
      expect(screen.getByText(/gdpr\.preview\.rows:4/)).toHaveTextContent("note");
      expect(deGdpr.preview.model[labelKey]).toBeTruthy();
      expect(enGdpr.preview.model[labelKey]).toBeTruthy();
    },
  );

  it.each([true, false])(
    "says that a station host's contact data stays only when it does (%s)",
    (kept) => {
      state.preview = preview({ contact_kept_for_station: kept });
      renderModal();

      expect(screen.queryAllByText("gdpr.contact_kept_for_station")).toHaveLength(
        kept ? 1 : 0,
      );
    },
  );

  it("shows the approval in progress", () => {
    state.preview = preview();
    renderModal({ approving: true });

    expect(approveButton()).toHaveClass("ant-btn-loading");
  });

  it("lets the office cancel without approving", async () => {
    state.preview = preview();
    const { onApprove, onCancel } = renderModal();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onCancel).toHaveBeenCalledOnce();
    expect(onApprove).not.toHaveBeenCalled();
  });
});
