import { useId, type ReactNode } from "react";

interface DownloadScopeSectionProps {
  /** What the downloads in it cover, e.g. every station or one. */
  title: ReactNode;
  children: ReactNode;
}

/**
 * A station page's downloads, grouped by what they cover, so the station
 * picked for one group can't read as the scope of another group's downloads.
 * The station's own picker and button go in a `download-scope__station-row`.
 */
export default function DownloadScopeSection({
  title,
  children,
}: DownloadScopeSectionProps) {
  const headingId = useId();
  return (
    <section className="download-scope" aria-labelledby={headingId}>
      <h2 id={headingId} className="download-scope__title">
        {title}
      </h2>
      {children}
    </section>
  );
}
