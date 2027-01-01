/**
 * ``JobProgressDrawer`` lists every per-item outcome of a finished job: the
 * per-order jobs report their failures in ``result.errors``, the offers job
 * inside ``result.results``, and both have to show up with their reason.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { useJobMock } = vi.hoisted(() => ({ useJobMock: vi.fn() }));

vi.mock("@hooks/useJob", () => ({ useJob: useJobMock }));

vi.mock("@shared/utils/apiError", () => ({
  messageForErrorCode: (code: string) =>
    code === "background_job.worker_lost" ? "Bitte neu starten." : undefined,
}));

import { JobProgressDrawer } from "../JobProgressDrawer";

const finishedJob = (result: Record<string, unknown>) => ({
  data: { id: "job-1", status: "done", progress: {}, result },
  isLoading: false,
});

beforeEach(() => {
  useJobMock.mockReset();
});

describe("JobProgressDrawer", () => {
  it("lists the sent, the already sent and the failed orders of a document send", () => {
    useJobMock.mockReturnValue(
      finishedJob({
        total_processed: 3,
        successful: 2,
        failed: 1,
        results: [
          {
            order_id: "ord-1",
            order_number: "BE-1",
            document_number: "RE-1",
            success: true,
          },
          {
            order_id: "ord-2",
            order_number: "BE-2",
            document_number: "RE-2",
            success: true,
            already_sent: true,
          },
        ],
        errors: [
          {
            order_id: "ord-3",
            order_number: "BE-3",
            error: "PDF not yet uploaded",
            success: false,
          },
        ],
      }),
    );

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    expect(screen.getByText("RE-1")).toBeInTheDocument();
    expect(screen.getByText("RE-2")).toBeInTheDocument();
    expect(screen.getByText("BE-3")).toBeInTheDocument();
    expect(screen.getByText("PDF not yet uploaded")).toBeInTheDocument();
    expect(screen.getByText("job_progress.already_sent")).toBeInTheDocument();
    expect(screen.getByText("job_progress.failure")).toBeInTheDocument();
  });

  it("gives a known reason in the reader's language, any other as it came", () => {
    useJobMock.mockReturnValue(
      finishedJob({
        errors: [
          {
            order_id: "ord-1",
            error: "PDF not yet uploaded",
            error_code: "pdf_missing",
            success: false,
          },
          { order_id: "ord-2", error: "connection lost", success: false },
        ],
      }),
    );

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    expect(screen.getByText("job_progress.reasons.pdf_missing")).toBeInTheDocument();
    expect(screen.queryByText("PDF not yet uploaded")).not.toBeInTheDocument();
    expect(screen.getByText("connection lost")).toBeInTheDocument();
  });

  it("keys each row by its order, reseller or invoice, never by its position", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    useJobMock.mockReturnValue(
      finishedJob({
        results: [
          { order_id: "ord-1", document_number: "RE-1", success: true },
          { reseller_id: "res-1", reseller_name: "Hofladen", success: true },
          { invoice_id: "inv-1", invoice_number: "RE-2", success: true },
        ],
        errors: [{ order_id: "ord-3", error: "PDF not yet uploaded", success: false }],
      }),
    );

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    const rowKeys = Array.from(document.querySelectorAll("tr[data-row-key]")).map((row) =>
      row.getAttribute("data-row-key"),
    );
    expect(rowKeys).toEqual(["ord-1", "res-1", "inv-1", "ord-3"]);
    expect(consoleError.mock.calls.flat().join(" ")).not.toContain("rowKey");
    consoleError.mockRestore();
  });

  it("still lists a failure the offers job keeps inside its results", () => {
    useJobMock.mockReturnValue(
      finishedJob({
        results: [
          {
            reseller_id: "res-1",
            reseller_name: "Hofladen",
            success: false,
            error: "No email address",
          },
        ],
      }),
    );

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    expect(screen.getByText("Hofladen")).toBeInTheDocument();
    expect(screen.getByText("No email address")).toBeInTheDocument();
  });

  it.each([
    ["background_job.worker_lost", "worker lost — no heartbeat within timeout", "Bitte neu starten."],
    ["some.unknown_code", "Something broke", "Something broke"],
  ])("gives a failed job's reason in the reader's language where its code has one: %s", (code, error, shown) => {
    useJobMock.mockReturnValue({
      data: { id: "job-1", status: "failed", progress: {}, result: {}, error, error_code: code, error_details: null },
      isLoading: false,
    });

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    expect(screen.getByText(shown)).toBeInTheDocument();
  });

  it("asks to keep nothing open while it polls a background job", () => {
    useJobMock.mockReturnValue({
      data: { id: "job-1", status: "running", progress: {}, result: {} },
      isLoading: false,
    });

    render(<JobProgressDrawer jobId="job-1" onClose={vi.fn()} />);

    expect(screen.getByText("job_progress.running")).toBeInTheDocument();
    expect(screen.queryByText("job_progress.keep_open")).not.toBeInTheDocument();
  });
});

describe("JobProgressDrawer with a job of the page's own", () => {
  const ownJob = (status: string, error = "") => ({
    status,
    error,
    progress: { processed: 1, successful: 1, failed: 0, total: 2 },
    result: {
      results: [{ reseller_id: "res-1", reseller_name: "Hofladen", success: true }],
      errors: [],
    },
  });

  beforeEach(() => {
    useJobMock.mockReturnValue({ data: undefined, isLoading: false });
  });

  it("opens without a job to poll and lists what is done while the rest runs", () => {
    render(
      <JobProgressDrawer jobId={null} job={ownJob("running")} onClose={vi.fn()} />,
    );

    expect(useJobMock).toHaveBeenCalledWith(null);
    expect(screen.getByText("job_progress.running")).toBeInTheDocument();
    expect(screen.getByText("job_progress.keep_open")).toBeInTheDocument();
    expect(screen.getByText("Hofladen")).toBeInTheDocument();
  });

  it.each([
    ["running", 0],
    ["done", 1],
  ])("closes on a click beside it only once nothing is sent: %s", (status, closed) => {
    const onClose = vi.fn();
    render(<JobProgressDrawer jobId={null} job={ownJob(status)} onClose={onClose} />);

    fireEvent.click(document.querySelector(".ant-drawer-mask")!);

    expect(onClose).toHaveBeenCalledTimes(closed);
  });

  it("keeps the rows next to the reason it stopped for", () => {
    render(
      <JobProgressDrawer
        jobId={null}
        job={ownJob("failed", "Still running.")}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText("Still running.")).toBeInTheDocument();
    expect(screen.getByText("Hofladen")).toBeInTheDocument();
    expect(screen.queryByText("job_progress.keep_open")).not.toBeInTheDocument();
  });

  it("stays closed without either", () => {
    render(<JobProgressDrawer jobId={null} job={null} onClose={vi.fn()} />);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
