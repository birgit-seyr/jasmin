/**
 * The arrow that opens a delivery station's edit dialog from a page showing the
 * station: for the office, where jasmin keeps the stations itself.
 */
import { render, screen } from "@testing-library/react";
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

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
const auth = vi.hoisted(() => ({ roles: ["office"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

const capabilities = vi.hoisted(() => ({ values: {} as Record<string, boolean> }));
vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: (name: string) => capabilities.values[name] ?? true,
}));

vi.mock("../../modals/DeliveryStationEditModal", () => ({
  default: (props: { deliveryStationId: string }) => (
    <div role="dialog">{`station ${props.deliveryStationId}`}</div>
  ),
}));

import OpenDeliveryStationButton from "../OpenDeliveryStationButton";

beforeEach(() => {
  auth.roles = ["office"];
  capabilities.values = {};
});

describe("OpenDeliveryStationButton", () => {
  it("opens the station's edit dialog for the office", async () => {
    render(<OpenDeliveryStationButton deliveryStationId="ds-1" />);
    await userEvent.click(
      screen.getByRole("button", { name: "commissioning.edit_delivery_station" }),
    );
    expect(screen.getByRole("dialog")).toHaveTextContent("station ds-1");
  });

  it("shows nothing where a host application keeps the delivery stations", () => {
    capabilities.values = { delivery_stations: false };
    render(<OpenDeliveryStationButton deliveryStationId="ds-1" />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows nothing without a station, or to a user outside the office", () => {
    render(<OpenDeliveryStationButton deliveryStationId={null} />);
    auth.roles = ["gardener"];
    render(<OpenDeliveryStationButton deliveryStationId="ds-1" />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
