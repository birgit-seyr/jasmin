import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { reloadPage } from "../reloadPage";

describe("reloadPage", () => {
  const originalLocation = window.location;
  const reloadOwn = vi.fn();

  beforeEach(() => {
    // jsdom's ``location.reload`` throws "Not implemented" — replace it.
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...originalLocation, reload: reloadOwn },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: originalLocation,
    });
    reloadOwn.mockReset();
  });

  it("reloads the own window where there is no frame", () => {
    reloadPage();

    expect(reloadOwn).toHaveBeenCalledTimes(1);
  });

  it("reloads the host page from inside its frame", () => {
    const reloadHost = vi.fn();
    vi.stubGlobal("top", { location: { reload: reloadHost } });

    reloadPage();

    expect(reloadHost).toHaveBeenCalledTimes(1);
    expect(reloadOwn).not.toHaveBeenCalled();
  });

  it("reloads the own window when the parent is of another origin", () => {
    vi.stubGlobal("top", {
      get location(): Location {
        throw new DOMException("Blocked a frame", "SecurityError");
      },
    });

    reloadPage();

    expect(reloadOwn).toHaveBeenCalledTimes(1);
  });
});
