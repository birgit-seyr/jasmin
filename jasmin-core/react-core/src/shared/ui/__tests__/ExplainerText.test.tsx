import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import ExplainerText from "../ExplainerText";

function styleOf(el: HTMLElement | null): CSSStyleDeclaration {
  if (!el) throw new Error("element not found");
  return el.style;
}

describe("ExplainerText", () => {
  it("renders the children under the Info heading", () => {
    render(<ExplainerText>Be careful!</ExplainerText>);

    expect(screen.getByText("common.info")).toBeInTheDocument();
    expect(screen.getByText("Be careful!")).toBeInTheDocument();
  });

  it("lets the caller set the panel's width and spacing", () => {
    const { container } = render(
      <ExplainerText maxWidth="20em" style={{ marginTop: 0 }}>
        plain
      </ExplainerText>,
    );
    const panel = container.firstChild as HTMLElement;
    expect(styleOf(panel).maxWidth).toBe("20em");
    expect(styleOf(panel).marginTop).toBe("0px");
  });

  it("marks the panel with an explanation icon hidden from screen readers", () => {
    const { container } = render(<ExplainerText>tip</ExplainerText>);

    const icon = container.querySelector("svg.explainer-text__icon");
    expect(icon).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it.each([
    ["an empty text", ""],
    ["a blank text", "  "],
    ["no text", null],
  ])("renders nothing, not even the heading or the icon, for %s", (_label, body) => {
    const { container } = render(<ExplainerText>{body}</ExplainerText>);

    expect(container).toBeEmptyDOMElement();
  });

  it("renders a body put together from several parts", () => {
    render(
      <ExplainerText>
        {"First part"}
        <br />
        {""}
      </ExplainerText>,
    );

    expect(screen.getByText("common.info")).toBeInTheDocument();
    expect(screen.getByText("First part")).toBeInTheDocument();
  });
});
