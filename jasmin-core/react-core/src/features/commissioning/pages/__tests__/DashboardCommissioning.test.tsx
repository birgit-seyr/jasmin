/**
 * DashboardCommissioning: the commissioning dashboard is a placeholder with
 * only a decorative mark.
 */

import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import DashboardCommissioning from "../DashboardCommissioning";

describe("DashboardCommissioning", () => {
  it("shows a placeholder mark hidden from screen readers and no text", () => {
    const { container } = render(<DashboardCommissioning />);

    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(container.textContent).toBe("");
  });
});
