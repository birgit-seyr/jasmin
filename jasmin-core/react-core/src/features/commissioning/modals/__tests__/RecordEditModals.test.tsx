/**
 * The reseller, supplier and delivery station dialogs opened from other pages:
 * they load the record, save it as its list does, reload the page's data after
 * a change, and reach the record's other dialogs from buttons of their own.
 */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  // An organic farm: only those see their suppliers' certificates.
  const tenant = makeUseTenantMock({ tenant: { organic_control_number: "DE-ECO-006" } });
  return { useTenant: () => tenant };
});

const api = vi.hoisted(() => ({
  reseller: vi.fn(),
  updateReseller: vi.fn(),
  station: vi.fn(),
  updateStation: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const retrieve = (path: string, request: (id: string) => unknown) =>
    function useRetrieve(id: string) {
      return useQuery({ queryKey: [path, id], queryFn: async () => request(id) });
    };
  return {
    useCommissioningResellersRetrieve: retrieve("reseller", api.reseller),
    getCommissioningResellersRetrieveQueryKey: (id: string) => ["reseller", id],
    commissioningResellersPartialUpdate: (id: string, body: unknown) =>
      api.updateReseller(id, body),
    useCommissioningDeliveryStationsRetrieve: retrieve("station", api.station),
    getCommissioningDeliveryStationsRetrieveQueryKey: (id: string) => ["station", id],
    commissioningDeliveryStationsPartialUpdate: (id: string, body: unknown) =>
      api.updateStation(id, body),
  };
});

// The list columns are the list pages' business; one text field is enough here.
const cityColumn = { title: "City", dataIndex: "city", key: "city", inputType: "text" };
vi.mock("@features/commissioning/hooks/columns/useResellerListColumns", () => ({
  useResellerListColumns: () => [cityColumn],
  saveAsReseller: (data: Record<string, unknown>) => ({ ...data, is_reseller: true }),
}));
vi.mock("@features/commissioning/hooks/columns/useSellerListColumns", () => ({
  useSellerListColumns: () => [
    { title: "Control number", dataIndex: "organic_control_number", key: "number", inputType: "text" },
  ],
}));
vi.mock("@features/commissioning/hooks/columns/useDeliveryStationListColumns", () => ({
  useDeliveryStationListColumns: () => [cityColumn],
}));

const { dialogStub } = vi.hoisted(() => ({
  dialogStub: (name: string) => ({
    default: ({ open, visible }: { open?: boolean; visible?: boolean }) =>
      open || visible ? name : null,
  }),
}));
vi.mock("../ResellerInvoiceSettingsModal", () => ({
  ResellerInvoiceSettingsModal: dialogStub("invoice settings").default,
}));
vi.mock("../OrganicCertificatesModal", () => dialogStub("certificates"));
vi.mock("../DeliveryStationDetailModal", () => dialogStub("station days"));
vi.mock("../DeliveryStationInfoModal", () => dialogStub("member info"));
vi.mock("../DeliveryStationFeeModal", () => dialogStub("fee"));

import ResellerEditModal from "../ResellerEditModal";
import SellerEditModal from "../SellerEditModal";
import DeliveryStationEditModal from "../DeliveryStationEditModal";

function renderDialog(dialog: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(<QueryClientProvider client={queryClient}>{dialog}</QueryClientProvider>);
  return { invalidate };
}

/** The field showing ``value``, once the dialog has filled its form and
 *  focused its first field; the field's element is replaced until then. */
async function focusedField(value: string) {
  await waitFor(() => expect(screen.getByDisplayValue(value)).toHaveFocus());
  return screen.getByDisplayValue(value);
}

async function changeCity(city: string) {
  const field = await focusedField("Greenville");
  await userEvent.clear(field);
  await userEvent.type(field, city);
  await userEvent.click(screen.getByRole("button", { name: "table.save" }));
}

beforeEach(() => {
  api.reseller.mockReset().mockResolvedValue({ id: "rs-1", city: "Greenville" });
  api.updateReseller.mockReset().mockImplementation(async (id, body) => ({ id, ...body }));
  api.station.mockReset().mockResolvedValue({ id: "ds-1", city: "Greenville" });
  api.updateStation.mockReset().mockImplementation(async (id, body) => ({ id, ...body }));
});

describe("ResellerEditModal", () => {
  it("saves the reseller as a reseller and reloads the page's data", async () => {
    const onClose = vi.fn();
    const { invalidate } = renderDialog(
      <ResellerEditModal resellerId="rs-1" onClose={onClose} />,
    );

    await changeCity("Hilltown");

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.updateReseller).toHaveBeenCalledWith(
      "rs-1",
      expect.objectContaining({ city: "Hilltown", is_reseller: true }),
    );
    expect(invalidate).toHaveBeenCalledWith();
  });

  it("reloads nothing when closed without a change", async () => {
    const onClose = vi.fn();
    const { invalidate } = renderDialog(
      <ResellerEditModal resellerId="rs-1" onClose={onClose} />,
    );
    await screen.findByDisplayValue("Greenville");

    await userEvent.click(screen.getByRole("button", { name: "table.cancel" }));

    expect(onClose).toHaveBeenCalled();
    expect(invalidate).not.toHaveBeenCalled();
  });

  it("opens the invoice settings from its own button", async () => {
    renderDialog(<ResellerEditModal resellerId="rs-1" onClose={vi.fn()} />);
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(
      within(dialog).getByRole("button", { name: /resellers\.invoice_settings_title/ }),
    );

    expect(screen.getByText("invoice settings")).toBeInTheDocument();
  });
});

describe("SellerEditModal", () => {
  it("offers the certificates as soon as a control number is typed, and keeps it while they are open", async () => {
    api.reseller.mockResolvedValue({ id: "rs-1", organic_control_number: "DE-ECO-006" });
    renderDialog(<SellerEditModal sellerId="rs-1" onClose={vi.fn()} />);
    const controlNumber = await focusedField("DE-ECO-006");
    const certificates = { name: /resellers\.organic_certificates/ };
    await userEvent.clear(controlNumber);
    expect(screen.queryByRole("button", certificates)).not.toBeInTheDocument();

    await userEvent.type(controlNumber, "DE-ECO-037");
    await userEvent.click(screen.getByRole("button", certificates));

    expect(screen.getByText("certificates")).toBeInTheDocument();
    expect(controlNumber).toHaveValue("DE-ECO-037");
    expect(api.updateReseller).not.toHaveBeenCalled();
  });
});

describe("DeliveryStationEditModal", () => {
  it("saves the station and reloads the page's data", async () => {
    const onClose = vi.fn();
    const { invalidate } = renderDialog(
      <DeliveryStationEditModal deliveryStationId="ds-1" onClose={onClose} />,
    );

    await changeCity("Hilltown");

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.updateStation).toHaveBeenCalledWith(
      "ds-1",
      expect.objectContaining({ city: "Hilltown" }),
    );
    expect(invalidate).toHaveBeenCalledWith();
  });

  it.each([
    ["delivery_stations.delivery_days", "station days"],
    ["delivery_stations.member_info_title", "member info"],
    ["delivery_stations.fee_title", "fee"],
  ])("opens the station's %s dialog from its own button", async (label, dialogName) => {
    renderDialog(<DeliveryStationEditModal deliveryStationId="ds-1" onClose={vi.fn()} />);
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(within(dialog).getByRole("button", { name: new RegExp(label) }));

    expect(screen.getByText(dialogName)).toBeInTheDocument();
  });
});
