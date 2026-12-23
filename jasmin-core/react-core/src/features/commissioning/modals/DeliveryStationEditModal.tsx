import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { type ReactNode, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  commissioningDeliveryStationsPartialUpdate,
  getCommissioningDeliveryStationsRetrieveQueryKey,
  useCommissioningDeliveryStationsRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type { PatchedDeliveryStationRequest } from "@shared/api/generated/models";
import { EditIcon, FeeIcon, LocationIcon } from "@shared/icons";
import { RecordEditModal, wrapApiFunctions } from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import {
  type DeliveryStationRow,
  useDeliveryStationListColumns,
} from "@features/commissioning/hooks/columns/useDeliveryStationListColumns";
import DeliveryStationDetailModal from "./DeliveryStationDetailModal";
import DeliveryStationFeeModal from "./DeliveryStationFeeModal";
import DeliveryStationInfoModal from "./DeliveryStationInfoModal";

type StationDialog = "days" | "info" | "fee";

interface DeliveryStationEditModalProps {
  deliveryStationId: string;
  onClose: () => void;
}

/**
 * A delivery station's edit dialog, as on the delivery station list, opened
 * from a page that shows the station, with its delivery days, member info and
 * fee a click away. A change reloads the page's data, which carries the
 * station's name.
 */
export default function DeliveryStationEditModal({
  deliveryStationId,
  onClose,
}: DeliveryStationEditModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: station } =
    useCommissioningDeliveryStationsRetrieve(deliveryStationId);
  const [openDialog, setOpenDialog] = useState<StationDialog | null>(null);
  const changed = useRef(false);

  const columns = useDeliveryStationListColumns();
  const apiFunctions = useMemo(
    () =>
      wrapApiFunctions<PatchedDeliveryStationRequest & TableRecord>({
        update: (id, payload) =>
          commissioningDeliveryStationsPartialUpdate(id, payload),
      }),
    [],
  );

  const close = () => {
    if (changed.current) void queryClient.invalidateQueries();
    onClose();
  };
  const closeDialog = () => setOpenDialog(null);
  // The fee and info dialogs fill their forms from the station, so it is
  // reloaded before the next one opens.
  const savedDialog = () => {
    changed.current = true;
    setOpenDialog(null);
    void queryClient.invalidateQueries({
      queryKey: getCommissioningDeliveryStationsRetrieveQueryKey(deliveryStationId),
    });
  };

  const actions: { dialog: StationDialog; icon: ReactNode; label: string }[] =
    [
      {
        dialog: "days",
        icon: <EditIcon />,
        label: t("delivery_stations.delivery_days"),
      },
      {
        dialog: "info",
        icon: <LocationIcon />,
        label: t("delivery_stations.member_info_title"),
      },
      { dialog: "fee", icon: <FeeIcon />, label: t("delivery_stations.fee_title") },
    ];

  return (
    <>
      <RecordEditModal<DeliveryStationRow>
        record={station as DeliveryStationRow | undefined}
        columns={columns}
        apiFunctions={apiFunctions}
        onClose={close}
        onSaveSuccess={() => {
          changed.current = true;
        }}
        extra={actions.map(({ dialog, icon, label }) => (
          <Button
            key={dialog}
            block
            icon={icon}
            className="record-modal-action"
            onClick={() => setOpenDialog(dialog)}
          >
            {label}
          </Button>
        ))}
      />
      {station && (
        <>
          <DeliveryStationDetailModal
            visible={openDialog === "days"}
            onClose={closeDialog}
            deliveryStation={station}
            onSave={savedDialog}
          />
          <DeliveryStationInfoModal
            open={openDialog === "info"}
            deliveryStation={station}
            onClose={closeDialog}
            onSaved={savedDialog}
          />
          <DeliveryStationFeeModal
            open={openDialog === "fee"}
            deliveryStation={station}
            onClose={closeDialog}
            onSaved={savedDialog}
          />
        </>
      )}
    </>
  );
}
