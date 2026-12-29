/**
 * ImportShares — what the page does with a validation-failed preview/apply.
 *
 * A 400 from either action carries the batch that failed: preview returns its
 * fields at the top level, apply nests them under ``batch``. The page has to
 * render THAT batch's per-row report — leaving the previously selected batch
 * on screen shows the office a stale (often empty) error table for a file that
 * was just rejected — toast the refusal rather than a raw batch field, and
 * refresh the history list the backend has already moved on. The page words
 * each row error from its code, and names the batch and the diff's sizes and
 * station days instead of showing internal ids.
 *
 * Everything around the two actions (selectors, explainer, mappings modal) is
 * stubbed; the API boundary is mocked rather than going through MSW. The error
 * extractor is deliberately NOT mocked: what reaches the toast is the whole
 * point of these tests.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import i18n from "@shared/i18n";

// ── Mocks ───────────────────────────────────────────────────────────────────

// Keys render as themselves, except the few whose interpolated values a test
// checks. A row error code with no text of its own comes back as its key, as
// i18next answers for a missing key.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: unknown) => {
      if (typeof options === "string") return options;
      const values = (options ?? {}) as Record<string, unknown>;
      if (key === "import_shares.row_errors.unknown_code") {
        return `no mapping for ${String(values.code)}`;
      }
      if (key === "import_shares.batch_title") {
        return `${String(values.file)} · ${String(values.week)}/${String(values.year)}`;
      }
      return key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// Referenced as a direct property value of the factory below, so it has to
// come from vi.hoisted.
const { notifyMock, isWeekInPastMock } = vi.hoisted(() => ({
  notifyMock: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
  },
  // The weeks the fixtures name are not read-only unless a test says so.
  isWeekInPastMock: vi.fn((_year?: number | null, _week?: number | null) => false),
}));
vi.mock("@shared/utils", () => ({
  notify: notifyMock,
  isWeekInPast: isWeekInPastMock,
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return {
    useTenant: () => tenant,
    useTimeFormat: () => ({ formatDateTime: (value: string) => `at ${value}` }),
    useVariationLabel: () => (label?: string | null) => `size of ${label}`,
    deliveryDayLabel: (await import("@shared/hooks/useDeliveryStationDays"))
      .deliveryDayLabel,
  };
});

vi.mock("@shared/selectors", () => ({
  WeekSelector: () => <div data-testid="week-selector" />,
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  StatusTag: (
    await vi.importActual<typeof import("@shared/ui/StatusTag")>(
      "@shared/ui/StatusTag",
    )
  ).default,
  ExplainerText: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="explainer">{children}</div>
  ),
  EmptyHint: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  PastWarningMessage: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="past-week-warning">{children}</div>
  ),
}));

vi.mock("@features/commissioning/modals", () => ({
  ExternalCodeMappingsModal: () => <div data-testid="mappings-modal" />,
}));

const previewMock = vi.fn<(...args: unknown[]) => Promise<unknown>>();
const applyMock = vi.fn<(...args: unknown[]) => Promise<unknown>>();
const uploadMock = vi.fn<(...args: unknown[]) => Promise<unknown>>();
const retrieveMock = vi.fn<(...args: unknown[]) => Promise<unknown>>();

const LIST_QUERY_KEY = ["share-import-batches"];

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningShareImportBatchesPreviewCreate: (...args: unknown[]) =>
    previewMock(...args),
  commissioningShareImportBatchesApplyCreate: (...args: unknown[]) =>
    applyMock(...args),
  commissioningShareImportBatchesUploadCreate: (...args: unknown[]) =>
    uploadMock(...args),
  getCommissioningShareImportBatchesOverviewListQueryKey: () => [
    "share-import-batches",
  ],
  useCommissioningShareImportBatchesOverviewList: () => ({
    data: [historyRow],
    isFetching: false,
  }),
  getCommissioningShareImportBatchesRetrieveQueryKey: (id: string) => [
    "share-import-batch",
    id,
  ],
  useCommissioningShareImportBatchesRetrieve: (
    id: string,
    options: { query: { enabled: boolean } },
  ) =>
    useQuery({
      queryKey: ["share-import-batch", id],
      queryFn: () => retrieveMock(id),
      enabled: options.query.enabled,
    }),
}));

// ── Fixtures ────────────────────────────────────────────────────────────────

// The batch the office picks from the history table: validated, no row errors.
const selectableBatch = {
  id: "batch-1",
  original_filename: "week15.csv",
  year: 2026,
  delivery_week: 15,
  status: "validated",
  row_count: 3,
  error_count: 0,
  validation_report: {},
  validation_errors: {},
  diff_report: {},
  created_at: "2026-04-01T09:00:00Z",
  applied_at: null,
};

// The history lists a batch without its reports.
const historyRow = {
  id: selectableBatch.id,
  original_filename: selectableBatch.original_filename,
  year: selectableBatch.year,
  delivery_week: selectableBatch.delivery_week,
  status: selectableBatch.status,
  row_count: selectableBatch.row_count,
  error_count: selectableBatch.error_count,
  created_at: selectableBatch.created_at,
};

const ROW_ERROR_MESSAGE = "unknown delivery_station_code: 'STN-NOPE'";
// The row error's own text, worded from its code and params.
const ROW_ERROR = "no mapping for STN-NOPE";

// What the 400 carries: the same batch, re-validated and now failing.
const failedBatch = {
  ...selectableBatch,
  status: "failed",
  error_count: 1,
  validation_report: { "2": [ROW_ERROR_MESSAGE] },
  validation_errors: {
    "2": [
      {
        code: "unknown_code",
        params: { column: "delivery_station_code", code: "STN-NOPE" },
        message: ROW_ERROR_MESSAGE,
      },
    ],
  },
};

// The code/message pair the viewset puts beside the batch, verbatim.
const VALIDATION_FAILED_BODY = {
  code: "share_import.validation_failed",
  message: "Some rows in the file are invalid, so the import was not applied.",
};

/** What the real extractor should produce for a code that has a locale entry. */
function expectedToastFor(code: string): string {
  const translated = i18n.t(`errors.${code}`);
  return translated === `errors.${code}` ? "" : translated;
}

function rejection(data: unknown) {
  return Object.assign(new Error("Request failed with status code 400"), {
    isAxiosError: true,
    response: { status: 400, data },
  });
}

import ImportShares from "../ImportShares";

function renderPage(
  wrap: (node: React.ReactNode) => React.ReactNode = (node) => node,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidateQueries = vi.spyOn(queryClient, "invalidateQueries");
  render(
    wrap(
      <QueryClientProvider client={queryClient}>
        <ImportShares />
      </QueryClientProvider>,
    ),
  );
  return { invalidateQueries };
}

/** Select the history row, which is what puts a batch on screen to act on. */
async function selectBatch(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByText("week15.csv"));
  await screen.findByText("import_shares.preview_btn");
}

// ── Tests ───────────────────────────────────────────────────────────────────

describe("ImportShares validation-failed handling", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    retrieveMock.mockResolvedValue(selectableBatch);
    isWeekInPastMock.mockReturnValue(false);
  });

  it("renders the per-row report from a failed preview's 400 body", async () => {
    // Preview returns the batch fields at the top level, next to code/message.
    previewMock.mockRejectedValue(
      rejection({ ...failedBatch, ...VALIDATION_FAILED_BODY }),
    );
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    // The selected batch has no row errors, so the table starts empty.
    expect(screen.queryByText(ROW_ERROR)).not.toBeInTheDocument();

    await user.click(screen.getByText("import_shares.preview_btn"));

    expect(await screen.findByText(ROW_ERROR)).toBeInTheDocument();
  });

  it("renders the per-row report from a failed apply's nested batch", async () => {
    applyMock.mockRejectedValue(
      rejection({
        ...VALIDATION_FAILED_BODY,
        detail: "Validation failed; cannot apply.",
        batch: failedBatch,
      }),
    );
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    await user.click(screen.getByText("import_shares.apply_btn"));

    expect(await screen.findByText(ROW_ERROR)).toBeInTheDocument();
  });

  it("toasts the refusal, not a raw field of the batch beside it", async () => {
    // The real extractor runs here. Without the code/message pair in the body
    // it walks the batch's own fields and toasts the first string it finds —
    // the batch id, a raw identifier the office cannot act on.
    previewMock.mockRejectedValue(
      rejection({ ...failedBatch, ...VALIDATION_FAILED_BODY }),
    );
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    await user.click(screen.getByText("import_shares.preview_btn"));

    await waitFor(() => expect(notifyMock.error).toHaveBeenCalled());
    const toast = notifyMock.error.mock.calls.at(-1)?.[0];
    expect(toast).toBe(expectedToastFor(VALIDATION_FAILED_BODY.code));
    expect(toast).not.toBe(selectableBatch.id);
    expect(toast).not.toBe(failedBatch.original_filename);
    expect(toast).not.toBe("import_shares.action_failed");
  });

  it("refreshes the history list so its row matches the failed batch", async () => {
    // The backend persisted the failure before answering, so the cached row
    // still carries the pre-failure status until the list is invalidated.
    previewMock.mockRejectedValue(
      rejection({ ...failedBatch, ...VALIDATION_FAILED_BODY }),
    );
    const user = userEvent.setup();
    const { invalidateQueries } = renderPage();
    await selectBatch(user);
    invalidateQueries.mockClear();

    await user.click(screen.getByText("import_shares.preview_btn"));

    await waitFor(() =>
      expect(invalidateQueries).toHaveBeenCalledWith({
        queryKey: LIST_QUERY_KEY,
      }),
    );
  });

  it("keeps the batch on screen, and the list untouched, when the failure carries no batch", async () => {
    const code = "share_import.batch_in_terminal_status";
    previewMock.mockRejectedValue(rejection({ code, message: "no" }));
    const user = userEvent.setup();
    const { invalidateQueries } = renderPage();
    await selectBatch(user);
    invalidateQueries.mockClear();

    await user.click(screen.getByText("import_shares.preview_btn"));

    await waitFor(() =>
      expect(notifyMock.error).toHaveBeenCalledWith(expectedToastFor(code)),
    );
    expect(screen.getByText("import_shares.preview_btn")).toBeInTheDocument();
    expect(screen.queryByText(ROW_ERROR)).not.toBeInTheDocument();
    // Nothing was recovered from the error, so there is nothing to resync.
    expect(invalidateQueries).not.toHaveBeenCalled();
  });

  it("shows the server's message for a reason without a text of its own", async () => {
    previewMock.mockRejectedValue(
      rejection({
        ...failedBatch,
        ...VALIDATION_FAILED_BODY,
        error_count: 3,
        validation_errors: {
          ...failedBatch.validation_errors,
          "3": [{ code: null, params: {}, message: "stored as plain text" }],
          "4": [{ code: "brand_new", params: {}, message: "a newer reason" }],
          file: [{ code: null, params: {}, message: "unreadable" }],
        },
      }),
    );
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    await user.click(screen.getByText("import_shares.preview_btn"));

    expect(await screen.findByText(ROW_ERROR)).toBeInTheDocument();
    expect(screen.getByText("stored as plain text")).toBeInTheDocument();
    expect(screen.getByText("a newer reason")).toBeInTheDocument();
    expect(screen.queryByText(ROW_ERROR_MESSAGE)).not.toBeInTheDocument();
    // The file-wide reason's row is named, not keyed.
    const errorsCard = screen
      .getByText("import_shares.errors")
      .closest(".ant-card") as HTMLElement;
    expect(within(errorsCard).getByText("import_shares.columns.file")).toBeInTheDocument();
    expect(within(errorsCard).queryByText("file")).not.toBeInTheDocument();
  });
});

describe("ImportShares batch on screen", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    retrieveMock.mockResolvedValue(selectableBatch);
    isWeekInPastMock.mockReturnValue(false);
  });

  it("does not re-render in a loop on mount", async () => {
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByText("week15.csv");
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  it("loads an earlier import's report when it is opened", async () => {
    retrieveMock.mockResolvedValue(failedBatch);
    const user = userEvent.setup();
    renderPage();
    expect(retrieveMock).not.toHaveBeenCalled();

    await selectBatch(user);

    expect(await screen.findByText(ROW_ERROR)).toBeInTheDocument();
    expect(retrieveMock).toHaveBeenCalledWith("batch-1");
  });

  it("opens an earlier import from the keyboard", async () => {
    const user = userEvent.setup();
    renderPage();

    screen.getByRole("button", { name: "week15.csv" }).focus();
    await user.keyboard("{Enter}");

    expect(await screen.findByText("import_shares.preview_btn")).toBeInTheDocument();
  });

  it("names the batch by its file and week, not its id", async () => {
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    expect(screen.getByText("week15.csv · 15/2026")).toBeInTheDocument();
    expect(screen.queryByText(/batch-1/)).not.toBeInTheDocument();
    expect(screen.getAllByText("import_shares.status.validated")).not.toHaveLength(0);
    // The history shows the upload time in the tenant's format.
    expect(screen.getByText("at 2026-04-01T09:00:00Z")).toBeInTheDocument();
  });

  it("names the diff's sizes and station days, and an old diff's by id", async () => {
    previewMock.mockResolvedValue({
      ...selectableBatch,
      status: "preview_ready",
      diff_report: {
        added: [
          {
            variation_id: "VaRiAtIoN001",
            delivery_station_day_id: "StAtIoNdAy01",
            variation_label: "Gemüse - M",
            station_name: "Hofladen",
            delivery_day_number: 2,
            quantity: 4,
          },
        ],
        removed: [
          {
            variation_id: "VaRiAtIoN002",
            delivery_station_day_id: "StAtIoNdAy02",
            quantity: 2,
          },
        ],
        totals: { added: 1, updated: 0, removed: 1 },
      },
    });
    const user = userEvent.setup();
    renderPage();
    await selectBatch(user);

    await user.click(screen.getByText("import_shares.preview_btn"));

    expect(await screen.findByText("size of Gemüse - M")).toBeInTheDocument();
    // The weekday in the reader's language, from the stored day number.
    expect(screen.getByText("delivery.mi - Hofladen")).toBeInTheDocument();
    expect(screen.queryByText("VaRiAtIoN001")).not.toBeInTheDocument();
    expect(screen.getByText("VaRiAtIoN002")).toBeInTheDocument();
    expect(screen.getByText("StAtIoNdAy02")).toBeInTheDocument();
    expect(notifyMock.success).toHaveBeenCalledWith("import_shares.preview_done");
  });
});

describe("ImportShares in a read-only week", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    retrieveMock.mockResolvedValue(selectableBatch);
    isWeekInPastMock.mockReturnValue(true);
  });

  it("says the week is read-only and takes no upload or apply", async () => {
    const user = userEvent.setup();
    renderPage();

    expect(screen.getByTestId("past-week-warning")).toHaveTextContent(
      "table.past_week_readonly",
    );
    expect(
      screen.getByRole("button", { name: "import_shares.upload_btn" }),
    ).toBeDisabled();

    await selectBatch(user);
    expect(
      screen.getByRole("button", { name: "import_shares.apply_btn" }),
    ).toBeDisabled();
  });
});
