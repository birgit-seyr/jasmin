/**
 * ``useBulkEmailSend`` follows a bulk email send in the progress drawer: by
 * the background job's id where the backend queues one, else by repeating the
 * request with the ids it had no time for.
 */

import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => {
  // The same function on every render, as i18next's own.
  const t = (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key;
  return {
    useTranslation: () => ({
      t,
      i18n: { language: "de", changeLanguage: () => Promise.resolve() },
    }),
    Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
    initReactI18next: { type: "3rdParty", init: () => {} },
  };
});

const { hasJobs } = vi.hoisted(() => ({ hasJobs: { current: true } }));
vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: () => hasJobs.current,
}));

import type { BulkEmailSendResult } from "@shared/api/generated/models";
import { useBulkEmailSend } from "../useBulkEmailSend";

/** One request's answer: ``sent`` went out, ``failed`` didn't, ``left`` is for
 * the next request. */
const answer = (
  sent: string[],
  failed: string[],
  left: string[],
): BulkEmailSendResult => ({
  total_processed: sent.length + failed.length,
  successful: sent.length,
  failed: failed.length,
  results: sent.map((order_id) => ({ order_id, success: true })),
  errors: failed.map((order_id) => ({ order_id, success: false })),
  remaining_ids: left,
});

/** An answer the test hands over when it is ready. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const sendEmails = vi.fn();
const onClose = vi.fn();

const renderSend = () =>
  renderHook(() => useBulkEmailSend(sendEmails, onClose));

beforeEach(() => {
  sendEmails.mockReset();
  onClose.mockReset();
});

describe("useBulkEmailSend with a background job", () => {
  beforeEach(() => {
    hasJobs.current = true;
  });

  it("hands the job's id to the drawer and sends no second request", async () => {
    sendEmails.mockResolvedValue({
      job_id: "job-1",
      kind: "offer.bulk_send",
      status: "queued",
    });
    const { result } = renderSend();

    await act(() => result.current.send(["a", "b"]));

    expect(result.current.drawer).toMatchObject({ jobId: "job-1", job: null });
    expect(sendEmails).toHaveBeenCalledTimes(1);

    act(() => result.current.drawer.onClose());

    expect(result.current.drawer).toMatchObject({ jobId: null, job: null });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("useBulkEmailSend within the request", () => {
  beforeEach(() => {
    hasJobs.current = false;
  });

  it("keeps send the same function while the drawer moves on", async () => {
    sendEmails.mockResolvedValue(answer(["a"], [], []));
    const { result } = renderSend();
    const { send } = result.current;

    await act(() => send(["a"]));

    expect(result.current.drawer.job?.status).toBe("done");
    expect(result.current.send).toBe(send);
  });

  it("opens the drawer before the first answer", async () => {
    const first = deferred<BulkEmailSendResult>();
    sendEmails.mockReturnValueOnce(first.promise);
    const { result } = renderSend();

    act(() => void result.current.send(["a", "b"]));

    expect(result.current.drawer.job).toMatchObject({
      status: "running",
      progress: { processed: 0, successful: 0, failed: 0, total: 2 },
    });

    await act(async () => first.resolve(answer(["a", "b"], [], [])));

    expect(result.current.drawer.job?.status).toBe("done");
  });

  it("shows a send that fits into one request as done", async () => {
    sendEmails.mockResolvedValue(answer(["a"], ["b"], []));
    const { result } = renderSend();

    await act(() => result.current.send(["a", "b"]));

    expect(sendEmails).toHaveBeenCalledTimes(1);
    expect(result.current.drawer.jobId).toBeNull();
    expect(result.current.drawer.job).toMatchObject({
      status: "done",
      progress: { processed: 2, successful: 1, failed: 1, total: 2 },
    });
  });

  it("repeats with the ids left over and adds the answers up", async () => {
    const second = deferred<BulkEmailSendResult>();
    sendEmails
      .mockResolvedValueOnce(answer(["a"], [], ["b", "c"]))
      .mockReturnValueOnce(second.promise)
      .mockResolvedValueOnce(answer(["c"], [], []));
    const { result } = renderSend();

    await act(() => result.current.send(["a", "b", "c"]));

    expect(result.current.drawer.job).toMatchObject({
      status: "running",
      progress: { processed: 1, successful: 1, failed: 0, total: 3 },
    });

    await act(async () => second.resolve(answer([], ["b"], ["c"])));

    await waitFor(() =>
      expect(result.current.drawer.job?.status).toBe("done"),
    );
    expect(sendEmails.mock.calls).toEqual([
      [["a", "b", "c"]],
      [["b", "c"]],
      [["c"]],
    ]);
    expect(result.current.drawer.job).toMatchObject({
      progress: { processed: 3, successful: 2, failed: 1, total: 3 },
      result: {
        results: [
          { order_id: "a", success: true },
          { order_id: "c", success: true },
        ],
        errors: [{ order_id: "b", success: false }],
      },
    });
  });

  it("keeps the results so far next to the reason when a later request fails", async () => {
    sendEmails
      .mockResolvedValueOnce(answer(["a"], [], ["b"]))
      .mockRejectedValueOnce({
        isAxiosError: true,
        response: { status: 409, data: { message: "Still running." } },
      });
    const { result } = renderSend();

    await act(() => result.current.send(["a", "b"]));

    await waitFor(() =>
      expect(result.current.drawer.job).toMatchObject({
        status: "failed",
        error: "Still running.",
        progress: { processed: 1, total: 2 },
        result: { results: [{ order_id: "a", success: true }] },
      }),
    );
    expect(sendEmails).toHaveBeenCalledTimes(2);
  });

  it("leaves a failing first request to the caller and closes the drawer", async () => {
    const error = new Error("no mail server");
    sendEmails.mockRejectedValue(error);
    const { result } = renderSend();

    await act(() =>
      expect(result.current.send(["a"])).rejects.toBe(error),
    );

    expect(result.current.drawer).toMatchObject({ jobId: null, job: null });
  });

  it("stops after the request under way when the drawer closes, and reports its end too", async () => {
    const second = deferred<BulkEmailSendResult>();
    sendEmails
      .mockResolvedValueOnce(answer(["a"], [], ["b", "c"]))
      .mockReturnValueOnce(second.promise);
    const { result } = renderSend();
    await act(() => result.current.send(["a", "b", "c"]));

    act(() => result.current.drawer.onClose());

    expect(result.current.drawer.job).toBeNull();
    expect(onClose).toHaveBeenCalledTimes(1);

    await act(async () => second.resolve(answer(["b"], [], ["c"])));

    expect(sendEmails).toHaveBeenCalledTimes(2);
    expect(result.current.drawer.job).toBeNull();
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("stops after the request under way when the page is left", async () => {
    const second = deferred<BulkEmailSendResult>();
    sendEmails
      .mockResolvedValueOnce(answer(["a"], [], ["b", "c"]))
      .mockReturnValueOnce(second.promise);
    const { result, unmount } = renderSend();
    await act(() => result.current.send(["a", "b", "c"]));

    unmount();
    await act(async () => second.resolve(answer(["b"], [], ["c"])));

    expect(sendEmails).toHaveBeenCalledTimes(2);
  });
});
