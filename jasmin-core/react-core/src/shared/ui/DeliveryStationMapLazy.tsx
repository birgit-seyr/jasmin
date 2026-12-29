import { Button } from "antd";
import { Suspense, lazy, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { DeliveryStationMapProps } from "./DeliveryStationMap";
import LoadingState from "./LoadingState";
import "./DeliveryStationMapLazy.css";

// Leaflet (+ react-leaflet + its CSS) weighs ~45 kB gzip. The @shared/ui
// barrel sits on the app-boot path (App.tsx imports it), so a plain re-export
// of DeliveryStationMap would drag Leaflet into the entry chunk for EVERY
// page — that blew the entry-chunk size budget in CI. This wrapper defers the
// whole map bundle into its own async chunk, fetched only when a map actually
// renders (type-only imports above are erased at build time and pull nothing).
const LazyInner = lazy(() => import("./DeliveryStationMap"));

export default function DeliveryStationMapLazy(props: DeliveryStationMapProps) {
  const { t } = useTranslation();
  // The tiles come from OpenStreetMap's servers, which see the visitor's IP
  // address and this page's origin, so nothing is requested before the click.
  const [mapRequested, setMapRequested] = useState(false);
  // The button leaves the page with the click; the container around both
  // states takes the focus, so a keyboard user stays at the map.
  const containerRef = useRef<HTMLDivElement>(null);
  const height = props.height ?? 320;

  const requestMap = () => {
    setMapRequested(true);
    containerRef.current?.focus();
  };

  return (
    <div ref={containerRef} tabIndex={-1}>
      {mapRequested ? (
        <Suspense
          fallback={
            <div
              className="jasmin-station-map-loading flex-center"
              style={{ height }}
            >
              <LoadingState />
            </div>
          }
        >
          <LazyInner {...props} />
        </Suspense>
      ) : (
        <div className="jasmin-station-map-prompt" style={{ height }}>
          <span>{t("delivery.map_load_hint")}</span>
          <Button onClick={requestMap}>{t("delivery.map_load")}</Button>
        </div>
      )}
    </div>
  );
}
