import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { notify } from "@shared/utils";
import { getServerErrorMessage } from "@shared/utils/apiError";
import { useAutoSave } from "./useAutoSave";

interface AutoSavedSettingsConfig {
  // The hook keys its fetch effect on ``tenant?.id`` so a tenant switch
  // triggers a re-fetch. The backend itself derives the tenant from the
  // request (subdomain → ``request.tenant``); the id here is only a
  // re-render signal, never sent in the request.
  tenant: { id: string; [key: string]: unknown } | null;
  fetchSettings: () => Promise<unknown>;
  saveSettings: (
    data: { settings: Record<string, unknown> },
  ) => Promise<unknown>;
  initialSettings?: Record<string, unknown>;
  autoSave?: boolean;
  /**
   * Debounce window for text-input changes. Single-click types
   * (``select`` / ``checkbox`` / ``switch`` / ``file``) fire at 0 ms
   * regardless — that policy lives in ``useAutoSave``.
   */
  autoSaveDelay?: number;
  /**
   * Called (and awaited) after a successful save. Pass
   * ``useTenant().refreshTenant`` so app-wide ``getSetting()`` readers
   * (pricing, PDFs, columns, packing mode, …) pick up the new values
   * instead of computing against stale ``currentTenant.settings`` until
   * a full reload.
   */
  onSaved?: () => void | Promise<void>;
}

/**
 * The settings changed on a page and not saved yet, by key. A save sends these
 * alone: the others are as old as the page, and sent along they would undo
 * what a colleague changed since. The returned object is stable.
 */
export function useUnsavedSettings() {
  const unsavedRef = useRef(new Map<string, unknown>());
  return useMemo(
    () => ({
      add: (key: string, value: unknown) => {
        unsavedRef.current.set(key, value);
      },
      values: (): Record<string, unknown> =>
        Object.fromEntries(unsavedRef.current),
      /** Takes saved settings off the list. One changed again while its save
       *  was in flight holds another value by now and stays. */
      dropSaved: (saved: Record<string, unknown>) => {
        for (const [key, value] of Object.entries(saved)) {
          if (unsavedRef.current.get(key) === value) {
            unsavedRef.current.delete(key);
          }
        }
      },
      clear: () => {
        unsavedRef.current.clear();
      },
    }),
    [],
  );
}

export const useAutoSavedSettings = ({
  tenant,
  fetchSettings,
  saveSettings,
  initialSettings = {},
  autoSave = true,
  autoSaveDelay = 500,
  onSaved,
}: AutoSavedSettingsConfig) => {
  const { t } = useTranslation();
  const tRef = useRef(t);
  const [settings, setSettings] = useState<Record<string, unknown>>(
    initialSettings,
  );
  const [loading, setLoading] = useState(true);
  const unsavedSettings = useUnsavedSettings();

  // Stable refs for callback props to avoid re-render loops
  const fetchSettingsRef = useRef(fetchSettings);
  const saveSettingsRef = useRef(saveSettings);
  const onSavedRef = useRef(onSaved);
  const tenantRef = useRef(tenant);
  // `initialSettings` defaults to `{}` — a fresh object identity every render.
  // Reading via ref keeps `loadSettings` identity tied to `tenant?.id` only;
  // listing it directly would invalidate the callback on every parent render.
  const initialSettingsRef = useRef(initialSettings);
  // A layout effect, so the refs hold this render's values before any
  // passive effect (the fetch, the autosave timer) reads them.
  useLayoutEffect(() => {
    tRef.current = t;
    fetchSettingsRef.current = fetchSettings;
    saveSettingsRef.current = saveSettings;
    onSavedRef.current = onSaved;
    tenantRef.current = tenant;
    initialSettingsRef.current = initialSettings;
  });

  // Save settings — uses refs to avoid depending on saveSettings.
  // ``useAutoSave`` owns the ``saving`` / ``hasChanges`` flags around its
  // own ``flush`` call; this body only does the actual PATCH. After a failed
  // one the settings stay unsaved and go out with the next change.
  const handleSave = useCallback(async (onSuccess?: () => void) => {
    const currentTenant = tenantRef.current;
    if (!currentTenant?.id) return;

    const changedSettings = unsavedSettings.values();

    try {
      // Nothing is left to send after a reset; an empty save would still
      // write a new version of the tenant settings.
      if (Object.keys(changedSettings).length > 0) {
        await saveSettingsRef.current({ settings: changedSettings });
        unsavedSettings.dropSaved(changedSettings);
        // Let app-wide readers (TenantContext.getSetting()) refresh before we
        // signal success, so a subsequent navigation sees the new values.
        await onSavedRef.current?.();
      }
      onSuccess?.();
    } catch (error) {
      // ``useAutoSave`` keeps the change unsaved and leaves telling the user
      // to this handler.
      notify.error(getServerErrorMessage(error) ?? tRef.current("settings.save_failed"));
      throw error;
    }
  }, [unsavedSettings]);

  const { hasChanges, saving, markChanged } = useAutoSave({
    enabled: autoSave && !loading && Boolean(tenant?.id),
    save: handleSave,
    debounceMs: autoSaveDelay,
  });

  // Fetch settings — only depends on tenant?.id (stable primitive)
  const loadSettings = useCallback(async () => {
    const currentTenant = tenantRef.current;
    if (!currentTenant?.id) {
      setLoading(false);
      return;
    }

    // The loaded settings replace the draft, its unsaved changes included.
    unsavedSettings.clear();
    setLoading(true);
    try {
      const response = await fetchSettingsRef.current();

      let fetchedSettings: Record<string, unknown> = {};

      if (response && Array.isArray(response) && response.length > 0) {
        fetchedSettings = response[0];
      } else if (response && !Array.isArray(response)) {
        fetchedSettings = response as Record<string, unknown>;
      } else {
        fetchedSettings = initialSettingsRef.current;
      }

      setSettings(fetchedSettings);
    } catch (error) {
      notify.error(getServerErrorMessage(error) ?? tRef.current("settings.load_failed"));
      setSettings(initialSettingsRef.current);
    } finally {
      setLoading(false);
    }
    // `tenant?.id` IS the dep — the body reads via ref to avoid touching
    // `tenant` identity, but we still want a fresh fetch when the id changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refetches per tenant id, not tenant identity
  }, [tenant?.id, unsavedSettings]);

  // Handle setting change. ``fieldType`` is the renderer ``type``
  // (e.g. ``"select"``, ``"checkbox"``, ``"input"``); ``useAutoSave``
  // uses it to decide whether to fire immediately or debounce. A ``key``
  // names a field of the settings row, never a path into one.
  const handleSettingChange = useCallback(
    (key: string, value: unknown, fieldType?: string) => {
      unsavedSettings.add(key, value);
      setSettings((prev) => ({ ...prev, [key]: value }));
      markChanged(fieldType);
    },
    [markChanged, unsavedSettings],
  );

  // Reset settings
  const handleReset = useCallback(() => {
    void loadSettings();
  }, [loadSettings]);

  // Get setting value
  const getSettingValue = useCallback(
    (key: string, defaultValue?: unknown) => {
      const value = settings[key];
      return value !== undefined ? value : defaultValue;
    },
    [settings],
  );

  // Load settings on mount and when tenant changes
  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  return {
    settings,
    loading,
    saving,
    hasChanges,
    handleSettingChange,
    handleSave,
    handleReset,
    getSettingValue,
    fetchSettings: loadSettings,
  };
};
