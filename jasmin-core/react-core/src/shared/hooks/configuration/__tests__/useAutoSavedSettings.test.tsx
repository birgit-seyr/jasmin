/**
 * What a settings page's autosave sends (``useAutoSavedSettings``): the
 * settings changed on the page and not saved yet, never the ones it only
 * loaded, which a colleague may have changed since.
 */
import React from "react";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const notifyError = vi.hoisted(() => vi.fn());
vi.mock("@shared/utils", () => ({ notify: { error: notifyError } }));

import { useAutoSavedSettings } from "../useAutoSavedSettings";

const TENANT = { id: "tenant-1" };
const STORED = {
  id: "settings-1",
  valid_from: "2026-04-06T00:00:00Z",
  show_washing: true,
  show_cleaning: true,
  order_number_prefix: "BE",
};

const fetchSettings = () => Promise.resolve([STORED]);
const saveSettings =
  vi.fn<(data: { settings: Record<string, unknown> }) => Promise<unknown>>();

/** The hook with the stored settings loaded. */
async function renderLoaded() {
  const { result } = renderHook(() =>
    useAutoSavedSettings({ tenant: TENANT, fetchSettings, saveSettings }),
  );
  await act(async () => {});
  return result;
}

const passDebounce = () =>
  act(async () => {
    vi.advanceTimersByTime(500);
  });

/** What each save sent, in order. */
const sent = () => saveSettings.mock.calls.map(([data]) => data.settings);

describe("useAutoSavedSettings", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    saveSettings.mockReset().mockResolvedValue(undefined);
    notifyError.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it("leaves out the settings it loaded but nobody touched", async () => {
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("show_washing", false));
    await passDebounce();

    expect(sent()).toEqual([{ show_washing: false }]);
    expect(result.current.hasChanges).toBe(false);
  });

  it("sends the changes made within one debounce window together", async () => {
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("show_washing", false));
    act(() => result.current.handleSettingChange("order_number_prefix", "B"));
    await passDebounce();

    expect(sent()).toEqual([{ show_washing: false, order_number_prefix: "B" }]);
  });

  it("sends a saved setting once, and again when it is changed back", async () => {
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("show_washing", false));
    await passDebounce();
    act(() => result.current.handleSettingChange("show_cleaning", false));
    await passDebounce();
    act(() => result.current.handleSettingChange("show_washing", true));
    await passDebounce();

    expect(sent()).toEqual([
      { show_washing: false },
      { show_cleaning: false },
      { show_washing: true },
    ]);
  });

  it("sends what was changed while a save was in flight with the next one", async () => {
    let finishFirstSave: () => void = () => {};
    saveSettings.mockImplementationOnce(
      () => new Promise<void>((resolve) => (finishFirstSave = resolve)),
    );
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("order_number_prefix", "B"));
    act(() => result.current.handleSettingChange("show_washing", false));
    await passDebounce();
    act(() => result.current.handleSettingChange("order_number_prefix", "BS"));
    await act(async () => finishFirstSave());
    expect(result.current.hasChanges).toBe(true);
    await passDebounce();

    expect(sent()).toEqual([
      { order_number_prefix: "B", show_washing: false },
      { order_number_prefix: "BS" },
    ]);
    expect(result.current.hasChanges).toBe(false);
  });

  it("sends what a failed save carried with the next change", async () => {
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {});
    saveSettings.mockRejectedValueOnce(new Error("refused"));
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("show_washing", false));
    await passDebounce();
    expect(notifyError).toHaveBeenCalledTimes(1);
    expect(result.current.hasChanges).toBe(true);

    act(() => result.current.handleSettingChange("show_cleaning", false));
    await passDebounce();

    expect(sent()).toEqual([
      { show_washing: false },
      { show_washing: false, show_cleaning: false },
    ]);
    consoleError.mockRestore();
  });

  it("saves nothing after a reset took the changes back", async () => {
    const result = await renderLoaded();

    act(() => result.current.handleSettingChange("show_washing", false));
    await act(async () => result.current.handleReset());
    await passDebounce();

    expect(saveSettings).not.toHaveBeenCalled();
    expect(result.current.getSettingValue("show_washing")).toBe(true);
    expect(result.current.hasChanges).toBe(false);
  });
});
