import { ConfigProvider, type ConfigProviderProps } from "antd";
import enUS from "antd/locale/en_US";
import { createElement } from "react";

type ToastTheme = Required<Pick<ConfigProviderProps, "theme" | "locale">>;

// Both are set from the start, to AntD's own defaults. <ConfigProvider> nests
// one more provider around its children for each of the two it is given, so
// one that arrived later would remount the toasts' holder, and AntD keeps
// calling the holder it mounted with the first toast: every later toast
// would open nowhere.
let toastTheme: ToastTheme = { theme: {}, locale: enUS };

/** Hands the app's AntD theme and locale to the toasts. The app shells call it
 * whenever either changes; the next toast renders with them. */
export function setToastTheme({
  theme,
  locale = enUS,
}: Pick<ToastTheme, "theme"> & Partial<ToastTheme>) {
  toastTheme = { theme, locale };
}

// AntD renders its static calls (`message.*` behind `notify`, a static
// `Modal.info`) in a root of their own, outside the app's <ConfigProvider>, so
// the theme is handed in here. The wrapper is registered at import, before a
// toast can open.
ConfigProvider.config({
  holderRender: (children) =>
    createElement(ConfigProvider, toastTheme, children),
});
