/**
 * DeliveryStationMemberModal: what a member reads about the station they pick
 * up at. The further pickup days and self-service show only where the office
 * set them. The station queries are the mocking boundary.
 */
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { weekdayLabel } from "@shared/utils/stationDayLabel";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const loaded = vi.hoisted(() => ({
  stationDay: {} as Record<string, unknown>,
  station: {} as Record<string, unknown>,
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningDeliveryStationsDaysRetrieve: () => ({
    data: loaded.stationDay,
    isLoading: false,
  }),
  useCommissioningDeliveryStationsRetrieve: () => ({ data: loaded.station }),
}));
vi.mock("@shared/ui", async () => ({
  DeliveryStationMap: () => null,
  LoadingState: (
    await vi.importActual<typeof import("@shared/ui/LoadingState")>(
      "@shared/ui/LoadingState",
    )
  ).default,
}));

import DeliveryStationMemberModal from "../DeliveryStationMemberModal";

const keyT = ((key: string) => key) as Parameters<typeof weekdayLabel>[0];
const MONDAY = 0;
const SATURDAY = 5;

function openModal() {
  render(<DeliveryStationMemberModal stationDayId="sd1" onClose={() => {}} />);
}

function rowValue(label: string) {
  const row = screen.getByText(label).closest("tr");
  return within(row as HTMLElement).getByRole("cell").textContent;
}

beforeEach(() => {
  loaded.stationDay = {
    id: "sd1",
    delivery_station: "st1",
    delivery_station_short_name: "Hof",
    delivery_day_number: MONDAY,
    additional_pickup_days: null,
  };
  loaded.station = { id: "st1", self_service: false };
});

describe("DeliveryStationMemberModal", () => {
  it("names the weekdays after the delivery day the share can still be picked up on", () => {
    loaded.stationDay.additional_pickup_days = 2;
    openModal();
    expect(rowValue("delivery_stations.also_pickup_on")).toBe(
      `${weekdayLabel(keyT, 1)}, ${weekdayLabel(keyT, 2)}`,
    );
  });

  it("carries the further pickup days over into the next week", () => {
    loaded.stationDay.delivery_day_number = SATURDAY;
    loaded.stationDay.additional_pickup_days = 2;
    openModal();
    expect(rowValue("delivery_stations.also_pickup_on")).toBe(
      `${weekdayLabel(keyT, 6)}, ${weekdayLabel(keyT, 0)}`,
    );
  });

  it("shows no further pickup days where the station has none", () => {
    loaded.stationDay.additional_pickup_days = 0;
    openModal();
    expect(
      screen.queryByText("delivery_stations.also_pickup_on"),
    ).not.toBeInTheDocument();
  });

  it("says the station is self-service where it is", () => {
    loaded.station.self_service = true;
    openModal();
    expect(rowValue("delivery_stations.self_service")).toBe("common.yes");
  });

  it("says nothing about self-service where the station leaves it off", () => {
    openModal();
    expect(
      screen.queryByText("delivery_stations.self_service"),
    ).not.toBeInTheDocument();
  });

  it("shows the station's info as the plain text it is typed as", () => {
    loaded.station.info = "Tor & Hof <b>offen</b>\nab 16 Uhr";
    openModal();
    expect(rowValue("delivery_stations.info")).toBe(
      "Tor & Hof <b>offen</b>\nab 16 Uhr",
    );
  });

  it("shows the pickup instructions with their formatting and nothing else", () => {
    loaded.stationDay.special_instructions =
      '<p>Schlüssel <strong>unter der Matte</strong></p><img src="https://tracker.example/p.gif">';
    openModal();
    const row = screen
      .getByText("delivery_stations.special_instructions")
      .closest("tr") as HTMLElement;
    expect(within(row).getByText("unter der Matte").tagName).toBe("STRONG");
    expect(row.querySelector("img")).toBeNull();
  });

  it("links to a photo kept elsewhere without loading it", () => {
    loaded.station.photo_link = "https://photos.example/mill.jpg";
    openModal();
    expect(
      screen.getByRole("link", { name: "delivery_stations.photo_open" }),
    ).toHaveAttribute("href", "https://photos.example/mill.jpg");
    expect(document.querySelector("img")).toBeNull();
  });

  it("shows the uploaded picture instead of the link", () => {
    loaded.station.picture = "/media/mill.jpg";
    loaded.station.photo_link = "https://photos.example/mill.jpg";
    openModal();
    expect(screen.getByAltText("Hof")).toHaveAttribute("src", "/media/mill.jpg");
    expect(
      screen.queryByText("delivery_stations.photo_open"),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["would run a script", "javascript:alert(1)"],
    ["would open a path of this site", "photos.example/mill.jpg"],
  ])("shows no link for an address that %s", (_what, address) => {
    loaded.station.photo_link = address;
    openModal();
    expect(
      screen.queryByText("delivery_stations.photo_open"),
    ).not.toBeInTheDocument();
  });
});
