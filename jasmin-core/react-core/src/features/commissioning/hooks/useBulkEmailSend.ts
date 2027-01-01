import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useCapability } from "@hooks/configuration/useCapability";
import type {
  BackgroundJobEnqueueResponse,
  BulkEmailSendResult,
} from "@shared/api/generated/models";
import type { FollowedJob } from "@shared/ui/JobProgressDrawer";
import { getErrorMessage } from "@shared/utils/apiError";

const addUp = (
  sent: BulkEmailSendResult,
  next: BulkEmailSendResult,
): BulkEmailSendResult => ({
  total_processed: sent.total_processed + next.total_processed,
  successful: sent.successful + next.successful,
  failed: sent.failed + next.failed,
  results: [...sent.results, ...next.results],
  errors: [...sent.errors, ...next.errors],
  remaining_ids: next.remaining_ids,
});

/**
 * Sends a selection of emails and follows the send in a ``JobProgressDrawer``,
 * which takes the returned ``drawer`` props.
 *
 * Where the backend runs background jobs it answers with a job's id, which the
 * drawer polls. Where it has none it sends for a few seconds per request and
 * returns the ids it had no time for: the hook repeats the request with those
 * until none are left and adds the answers up. The drawer then opens before
 * the first answer, as it says that the page has to stay open. The hook never
 * repeats a failed item, and closing the drawer or leaving the page ends the
 * repeating.
 *
 * ``send`` rejects when the first request fails; the caller reports that. It
 * stays the same function while ``sendEmails`` and ``onClose`` do.
 * ``onClose`` runs when the drawer closes, for the page to show the new "sent"
 * stamps, and again once the request still under way then has ended.
 */
export function useBulkEmailSend(
  sendEmails: (
    ids: string[],
  ) => Promise<BulkEmailSendResult | BackgroundJobEnqueueResponse>,
  onClose: () => void,
) {
  const { t } = useTranslation();
  // The email records and the background jobs come and go together.
  const hasJobs = useCapability("email_templates");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<FollowedJob | null>(null);
  // Counts up with each send and each close, so a running send can tell that
  // it is no longer the one on screen.
  const currentSend = useRef(0);

  useEffect(
    () => () => {
      currentSend.current += 1;
    },
    [],
  );

  const send = useCallback(
    async (ids: string[]): Promise<void> => {
      currentSend.current += 1;
      const thisSend = currentSend.current;
      const isOnScreen = () => currentSend.current === thisSend;

      let sent: BulkEmailSendResult = {
        total_processed: 0,
        successful: 0,
        failed: 0,
        results: [],
        errors: [],
        remaining_ids: ids,
      };
      const show = (status: string, error = "") =>
        setJob({
          status,
          error,
          result: sent,
          progress: {
            processed: ids.length - sent.remaining_ids.length,
            successful: sent.successful,
            failed: sent.failed,
            total: ids.length,
          },
        });

      if (!hasJobs) show("running");
      try {
        const first = await sendEmails(ids);
        if ("job_id" in first) {
          setJobId(first.job_id);
          return;
        }
        sent = first;
      } catch (requestError) {
        setJob(null);
        throw requestError;
      }

      const sendTheRest = async () => {
        let error = "";
        while (!error && sent.remaining_ids.length > 0 && isOnScreen()) {
          show("running");
          try {
            // A backend without background jobs never answers with one.
            const next = await sendEmails(sent.remaining_ids);
            sent = addUp(sent, next as BulkEmailSendResult);
          } catch (requestError) {
            error = getErrorMessage(requestError, t("common.action_failed"));
          }
        }
        if (!isOnScreen()) onClose();
        else show(error ? "failed" : "done", error);
      };
      void sendTheRest();
    },
    [hasJobs, onClose, sendEmails, t],
  );

  return {
    send,
    drawer: {
      jobId,
      job,
      onClose: () => {
        currentSend.current += 1;
        setJobId(null);
        setJob(null);
        onClose();
      },
    },
  };
}
