import { useCallback, useRef } from "react";

/**
 * For a page whose one list serves every storage: a save changes only the saved
 * row there, so after a save, picking another storage reads the list again for
 * what the server derives from it.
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
