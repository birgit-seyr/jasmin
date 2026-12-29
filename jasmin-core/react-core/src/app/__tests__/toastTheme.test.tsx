/**
 * Toasts open in a root of AntD's own, outside the app's ConfigProvider. The
 * theme the app shell hands over reaches them there.
 */
import { render, screen } from "@testing-library/react";
import { message, theme } from "antd";
import deDE from "antd/locale/de_DE";
import { MemoryRouter } from "react-router";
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

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: null, isAuthenticated: false, bootstrapping: true }),
}));
vi.mock("@shared/contexts/LocaleContext", () => ({
  useLocale: () => ({ language: "de", theme: "dark" }),
}));
vi.mock("@hooks/index", () => ({
  useTheme: () => ({}),
  useErrorDateFormat: () => undefined,
  useFarmTerms: () => undefined,
}));
vi.mock("@shared/i18n", () => ({
  default: { t: (key: string) => key },
  activateLanguage: vi.fn(),
}));
vi.mock("@shared/layout/UserMenu", () => ({ default: () => null }));

import notify from "@shared/utils/notify";
import JasminApp from "../JasminApp";
import { setToastTheme } from "../toastTheme";

function ToastBackground() {
  const { token } = theme.useToken();
  return <span data-testid="toast-background">{token.colorBgElevated}</span>;
}

const openBackgroundProbe = () =>
  message.open({ content: <ToastBackground />, duration: 0 });

const darkBackground = theme.getDesignToken({
  algorithm: theme.darkAlgorithm,
}).colorBgElevated;
const lightBackground = theme.getDesignToken().colorBgElevated;

beforeEach(() => {
  setToastTheme({ theme: {} });
});

describe("toast theme", () => {
  it("renders a toast in the theme handed over", async () => {
    setToastTheme({ theme: { algorithm: theme.darkAlgorithm } });

    openBackgroundProbe();

    expect(await screen.findByTestId("toast-background")).toHaveTextContent(
      darkBackground,
    );
  });

  it("gives the next toast a theme switched to since, and keeps the open one", async () => {
    setToastTheme({ theme: { algorithm: theme.darkAlgorithm } });
    notify.loading("Still open");
    await screen.findByText("Still open");

    setToastTheme({ theme: { algorithm: theme.defaultAlgorithm } });
    openBackgroundProbe();

    expect(await screen.findByTestId("toast-background")).toHaveTextContent(
      lightBackground,
    );
    expect(screen.getByText("Still open")).toBeInTheDocument();
  });

  it("still opens toasts after one opened before the app handed its theme over", async () => {
    notify.loading("Before the app");
    await screen.findByText("Before the app");

    setToastTheme({ theme: { algorithm: theme.darkAlgorithm }, locale: deDE });
    openBackgroundProbe();

    expect(await screen.findByTestId("toast-background")).toHaveTextContent(
      darkBackground,
    );
  });

  it("gets the dark theme from the tenant app", async () => {
    render(
      <MemoryRouter>
        <JasminApp />
      </MemoryRouter>,
    );

    openBackgroundProbe();

    expect(await screen.findByTestId("toast-background")).toHaveTextContent(
      darkBackground,
    );
  });
});
