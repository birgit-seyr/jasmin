import type { TFunction } from "i18next";
import { downloadBlob, notify, zipFilesToBlob, type ZipEntry } from "@shared/utils";

/**
 * Shared bulk-ZIP download orchestrator for the reseller documents (finalized
 * invoice e-PDFs, finalized delivery-note PDFs). One skeleton for both flows:
 *
 *   empty-input notice → fetch each record in parallel → build a ``ZipEntry``
 *   per record (``buildEntry`` returns ``null`` to skip a record that doesn't
 *   qualify, e.g. missing stored file) → empty-entries notice →
 *   ``zipFilesToBlob`` + ``downloadBlob`` → warn-on-skipped, error-on-failed.
 *
 * Callers supply only the parts that differ: the ``retrieve`` loader, the
 * per-record ``buildEntry`` (retrieve/eligibility/filename), the i18n keys and
 * the zip filename. A failed lookup or a failed ``buildEntry`` never sinks the
 * whole batch; it is reported apart from the skipped records, as trying again can
 * help there. Lives in its own
 * dependency-light module (only ``@shared/utils``) so the flows' heavier
 * dependencies stay confined to the per-flow wrappers.
 */
export async function downloadRecordsZip<T>({
  ids,
  retrieve,
  buildEntry,
  emptyKey,
  skippedKey,
  zipFilename,
  t,
}: {
  ids: string[];
  /** Fetch one record by id (throws on failure). */
  retrieve: (id: string) => Promise<T>;
  /** Build the ZIP entry for a record, or ``null`` to skip it. Throws when
   *  its file can't be loaded. */
  buildEntry: (record: T) => Promise<ZipEntry | null> | ZipEntry | null;
  /** i18n key for the "nothing qualified" subtle info notice. */
  emptyKey: string;
  /** i18n key for the "N records were skipped" warning (gets ``{ count }``). */
  skippedKey: string;
  zipFilename: string;
  t: TFunction;
}): Promise<void> {
  if (ids.length === 0) {
    notify.info(t(emptyKey));
    return;
  }

  // Fetch the records in parallel; a single failed lookup shouldn't sink the
  // whole batch, so null-out failures and count them.
  const records = await Promise.all(
    ids.map(async (id) => {
      try {
        return await retrieve(id);
      } catch {
        return null;
      }
    }),
  );

  const entries: ZipEntry[] = [];
  let skipped = 0;
  let failed = 0;

  for (const record of records) {
    if (record === null) {
      failed += 1;
      continue;
    }
    try {
      const entry = await buildEntry(record);
      if (entry === null) {
        skipped += 1;
        continue;
      }
      entries.push(entry);
    } catch {
      failed += 1;
    }
  }

  if (entries.length === 0 && failed === 0) {
    notify.info(t(emptyKey));
    return;
  }

  if (entries.length > 0) {
    const zipBlob = await zipFilesToBlob(entries);
    downloadBlob(zipBlob, zipFilename);
  }

  if (skipped > 0) {
    notify.warning(t(skippedKey, { count: skipped }));
  }
  if (failed > 0) {
    notify.error(t("download.bulk_zip_some_not_loaded", { count: failed }));
  }
}
