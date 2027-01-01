/**
 * ``TenantProvider`` re-reads the full tenant when the tab becomes visible
 * again, so a setting changed by another office user or in another tab (e.g.
 * ``onboarding_mode``) reaches ``getSetting`` without a reload. A refresh that
 * finds the same payload keeps the state object, so no consumer re-renders.
 *
 * Boundary mocked: the generated tenants API. The real tokenStore decides
 * whether the user is logged in.
 */
import { useContext } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({
  currentRetrieve: vi.fn(),
  tenantsRetrieve: vi.fn(),
}));

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  tenantsCurrentRetrieve: (...args: unknown[]) => api.currentRetrieve(...args),
  tenantsTenantsRetrieve: (...args: unknown[]) => api.tenantsRetrieve(...args),
}));

import { TenantContext, TenantProvider } from "../TenantContext";
import {
  clearAccessToken,
  setAccessToken,
} from "@shared/services/tokenStore";

const visibility = { state: "visible" as DocumentVisibilityState };
let renderCount = 0;

function Probe() {
  const context = useContext(TenantContext);
  renderCount += 1;
  return (
    <span data-testid="onboarding-mode">
      {String(context?.getSetting("onboarding_mode", "unset"))}
    </span>
  );
}

function fullTenant(onboardingMode: boolean) {
  return {
    id: "tenant-1",
    name: "Solawi",
    settings: { onboarding_mode: onboardingMode },
  };
}

function becomeVisibleAgain() {
  visibility.state = "hidden";
  document.dispatchEvent(new Event("visibilitychange"));
  visibility.state = "visible";
  document.dispatchEvent(new Event("visibilitychange"));
}

async function renderLoadedProvider() {
  render(
    <TenantProvider>
      <Probe />
    </TenantProvider>,
  );
  await waitFor(() =>
    expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false"),
  );
  expect(api.tenantsRetrieve).toHaveBeenCalledTimes(1);
}

beforeEach(() => {
  renderCount = 0;
  visibility.state = "visible";
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => visibility.state,
  });
  api.currentRetrieve.mockReset().mockResolvedValue({
    id: "tenant-1",
    name: "Solawi",
  });
  api.tenantsRetrieve.mockReset().mockResolvedValue(fullTenant(false));
  setAccessToken("access-token");
});

afterEach(() => {
  clearAccessToken();
});

describe("TenantProvider refresh when the tab becomes visible", () => {
  it("picks up a setting changed elsewhere", async () => {
    await renderLoadedProvider();
    api.tenantsRetrieve.mockResolvedValue(fullTenant(true));

    act(() => becomeVisibleAgain());

    await waitFor(() =>
      expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("true"),
    );
    expect(api.tenantsRetrieve).toHaveBeenCalledTimes(2);
  });

  it("does not fetch while the tab is hidden", async () => {
    await renderLoadedProvider();

    act(() => {
      visibility.state = "hidden";
      document.dispatchEvent(new Event("visibilitychange"));
    });

    expect(api.tenantsRetrieve).toHaveBeenCalledTimes(1);
  });

  it("does not fetch after logout", async () => {
    await renderLoadedProvider();
    clearAccessToken();

    act(() => becomeVisibleAgain());

    expect(api.tenantsRetrieve).toHaveBeenCalledTimes(1);
  });

  it("re-renders no consumer when the payload is unchanged", async () => {
    await renderLoadedProvider();
    const rendersBefore = renderCount;

    await act(async () => becomeVisibleAgain());
    await waitFor(() => expect(api.tenantsRetrieve).toHaveBeenCalledTimes(2));
    await act(async () => {});

    expect(renderCount).toBe(rendersBefore);
    expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false");
  });
});

describe("TenantProvider after a start without a connection", () => {
  function NameProbe() {
    const context = useContext(TenantContext);
    return (
      <span data-testid="tenant-name">
        {context?.tenant?.name ?? context?.error ?? "none"}
      </span>
    );
  }

  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    api.currentRetrieve
      .mockReset()
      .mockRejectedValueOnce(new Error("Network Error"))
      .mockResolvedValue({ id: "tenant-1", name: "Solawi" });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows no made-up tenant and loads it once the browser is back online", async () => {
    clearAccessToken();
    render(
      <TenantProvider>
        <NameProbe />
      </TenantProvider>,
    );
    // Only a failed start listens for the connection to return.
    expect(await screen.findByText("Network Error")).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event("online"));
    });

    await waitFor(() =>
      expect(screen.getByTestId("tenant-name")).toHaveTextContent("Solawi"),
    );
  });

  it("loads the tenant and its settings on the fetch after login", async () => {
    clearAccessToken();
    let refreshTenantFull: (() => Promise<void>) | undefined;
    function LoginProbe() {
      const context = useContext(TenantContext);
      refreshTenantFull = context?.refreshTenantFull;
      return <Probe />;
    }
    render(
      <TenantProvider>
        <LoginProbe />
      </TenantProvider>,
    );
    await waitFor(() => expect(api.currentRetrieve).toHaveBeenCalledTimes(1));

    setAccessToken("access-token");
    await act(async () => {
      await refreshTenantFull?.();
    });

    expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false");
    expect(api.tenantsRetrieve).toHaveBeenCalledTimes(1);
  });

  describe("while the browser reports no change of its connection", () => {
    const slimTenant = { id: "tenant-1", name: "Solawi" };

    beforeEach(() => {
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    async function advance(milliseconds: number) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(milliseconds);
      });
    }

    async function renderFailedStart() {
      render(
        <TenantProvider>
          <NameProbe />
          <Probe />
        </TenantProvider>,
      );
      await advance(0);
      expect(screen.getByTestId("tenant-name")).toHaveTextContent(
        "Network Error",
      );
      expect(api.currentRetrieve).toHaveBeenCalledTimes(1);
    }

    it("loads the tenant and its settings after two seconds, then stops trying", async () => {
      await renderFailedStart();

      await advance(2_000);

      expect(screen.getByTestId("tenant-name")).toHaveTextContent("Solawi");
      expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false");
      await advance(60_000);
      expect(api.currentRetrieve).toHaveBeenCalledTimes(2);
    });

    it("succeeds on the third try, 15 seconds after the start", async () => {
      api.currentRetrieve
        .mockReset()
        .mockRejectedValueOnce(new Error("Network Error"))
        .mockRejectedValueOnce(new Error("Network Error"))
        .mockRejectedValueOnce(new Error("Network Error"))
        .mockResolvedValue(slimTenant);
      await renderFailedStart();

      await advance(5_000);
      expect(api.currentRetrieve).toHaveBeenCalledTimes(3);
      expect(screen.getByTestId("tenant-name")).toHaveTextContent(
        "Network Error",
      );

      await advance(10_000);
      expect(screen.getByTestId("tenant-name")).toHaveTextContent("Solawi");
    });

    it("gives up after the third try until the tab is shown again", async () => {
      api.currentRetrieve
        .mockReset()
        .mockRejectedValue(new Error("Network Error"));
      await renderFailedStart();

      await advance(60_000);
      expect(api.currentRetrieve).toHaveBeenCalledTimes(4);

      api.currentRetrieve.mockResolvedValue(slimTenant);
      visibility.state = "hidden";
      document.dispatchEvent(new Event("visibilitychange"));
      await advance(0);
      expect(api.currentRetrieve).toHaveBeenCalledTimes(4);

      visibility.state = "visible";
      document.dispatchEvent(new Event("visibilitychange"));
      await advance(0);
      expect(api.currentRetrieve).toHaveBeenCalledTimes(5);
      expect(screen.getByTestId("tenant-name")).toHaveTextContent("Solawi");
    });

    it("keeps the settings when an earlier try answers last", async () => {
      let answerFirstTry: (tenant: typeof slimTenant) => void = () => {};
      api.currentRetrieve
        .mockReset()
        .mockRejectedValueOnce(new Error("Network Error"))
        .mockImplementationOnce(
          () =>
            new Promise((resolve) => {
              answerFirstTry = resolve;
            }),
        )
        .mockResolvedValue(slimTenant);
      await renderFailedStart();
      await advance(5_000);
      expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false");

      answerFirstTry(slimTenant);
      await advance(0);

      expect(screen.getByTestId("onboarding-mode")).toHaveTextContent("false");
      expect(api.tenantsRetrieve).toHaveBeenCalledTimes(1);
    });
  });
});
