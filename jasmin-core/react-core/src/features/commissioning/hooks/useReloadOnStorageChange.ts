import { useCallback, useRef } from "react";

/**
 * For a page whose one list serves every storage: a save leaves the list as it
 * was (the table holds the saved row), so after a save, picking another storage
 * reads the list again. Otherwise a row saved under the first storage shows its
 * old values when the office comes back to it.
 */
export function useReloadOnStorageChange(
  invalidateData: () => void,
  setSelectedStorage: (storage: string | null) => void,
) {
  const savedSinceLoad = useRef(false);
  const onSaveSuccess = useCallback(() => {
    savedSinceLoad.current = true;
  }, []);
  const selectStorage = useCallback(
    (storage: string | null) => {
      setSelectedStorage(storage);
      if (savedSinceLoad.current) {
        savedSinceLoad.current = false;
        invalidateData();
      }
    },
    [invalidateData, setSelectedStorage],
  );
  return { onSaveSuccess, selectStorage };
}
