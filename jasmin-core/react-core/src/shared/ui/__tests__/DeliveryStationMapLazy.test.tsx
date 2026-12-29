import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// Stands in for the Leaflet map, whose tiles would come from OpenStreetMap.
vi.mock("../DeliveryStationMap", () => ({
  default: () => <div data-testid="station-map" />,
}));

import DeliveryStationMapLazy from "../DeliveryStationMapLazy";

describe("DeliveryStationMapLazy", () => {
  it("requests no map before the click", () => {
    render(<DeliveryStationMapLazy markers={[]} />);

    expect(screen.queryByTestId("station-map")).not.toBeInTheDocument();
    expect(screen.getByText("delivery.map_load_hint")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "delivery.map_load" }),
    ).toBeInTheDocument();
  });

  it("loads the map after the click", async () => {
    const user = userEvent.setup();
    render(<DeliveryStationMapLazy markers={[]} />);

    await user.click(screen.getByRole("button", { name: "delivery.map_load" }));

    const map = await screen.findByTestId("station-map");
    expect(
      screen.queryByRole("button", { name: "delivery.map_load" }),
    ).not.toBeInTheDocument();
    // The focus stays at the map instead of falling back to the page.
    expect(document.activeElement).not.toBe(document.body);
    expect(document.activeElement).toContainElement(map);
  });
});
