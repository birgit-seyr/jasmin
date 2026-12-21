/**
 * EmailTemplateEditorModal: the subject and body of an email template, with
 * the template's variables shown as chips and inserted at the cursor of the
 * field last focused. The generated notifications client is the mocking
 * boundary; the editors are real.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const api = vi.hoisted(() => ({
  save: vi.fn(),
  saveOptions: null as null | { mutation: { onError: (err: unknown) => void } },
}));
const notifyMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: notifyMock,
}));
const DETAIL = vi.hoisted(() => ({
  slug: "subscription.confirmed",
  label: "Abo bestätigt",
  description: "",
  language: "de",
  available_languages: ["de"],
  subject: "Hallo {{ user.first_name }}",
  body_html: "<p>Dein Abo.</p><p><br></p><p>Grüße</p>",
  body_text: "",
  default_subject: "Hallo {{ user.first_name }}",
  default_body_html: "<p>Dein Abo.</p>",
  default_body_text: "",
  is_customized: true,
  variables: [
    { name: "user.first_name", label: "Vorname Mitglied", description: "" },
  ],
}));
vi.mock("@shared/api/generated/notifications/notifications", () => ({
  getNotificationsEmailTemplatesListQueryKey: () => ["email-templates"],
  getNotificationsEmailTemplatesRetrieveQueryKey: (slug: string) => [
    "email-templates",
    slug,
  ],
  useNotificationsEmailTemplatesRetrieve: () => ({
    data: DETAIL,
    isLoading: false,
  }),
  useNotificationsEmailTemplatesPartialUpdate: (
    options: typeof api.saveOptions,
  ) => {
    api.saveOptions = options;
    return { mutate: api.save, isPending: false };
  },
  useNotificationsEmailTemplatesReset: () => ({ mutate: vi.fn(), isPending: false }),
  useNotificationsEmailTemplatesTestSend: () => ({ mutate: vi.fn(), isPending: false }),
}));

import EmailTemplateEditorModal from "../EmailTemplateEditorModal";

function renderModal() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EmailTemplateEditorModal slug="subscription.confirmed" onClose={vi.fn()} />
    </QueryClientProvider>,
  );
}

const variableTag = () => screen.getByRole("button", { name: "Vorname Mitglied" });

const savedData = () =>
  (api.save.mock.lastCall?.[0] as { data: Record<string, string> }).data;

describe("EmailTemplateEditorModal", () => {
  it("shows the variables as chips and saves them as placeholders", async () => {
    api.save.mockClear();
    renderModal();

    const subject = screen.getByRole("textbox", {
      name: "email_templates.subject",
    });
    expect(subject).toHaveTextContent("Hallo Vorname Mitglied");

    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    expect(savedData()).toMatchObject({
      subject: "Hallo {{ user.first_name }}",
      body_html: "<p>Dein Abo.</p><p><br></p><p>Grüße</p>",
    });
  });

  it("shows the server's reason when a save is refused", () => {
    notifyMock.error.mockClear();
    renderModal();

    api.saveOptions!.mutation.onError({
      isAxiosError: true,
      response: {
        status: 400,
        data: {
          code: "test.refused",
          message: "Unbekannte Platzhalter: {{ user.nickname }}",
        },
      },
    });

    expect(notifyMock.error).toHaveBeenCalledWith(
      "Unbekannte Platzhalter: {{ user.nickname }}",
    );
  });

  it("inserts a variable into the body", async () => {
    api.save.mockClear();
    renderModal();

    await userEvent.click(variableTag());
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    expect(savedData().body_html).toBe(
      "<p>{{ user.first_name }}Dein Abo.</p><p><br></p><p>Grüße</p>",
    );
    expect(savedData().subject).toBe("Hallo {{ user.first_name }}");
  });

  it("inserts a variable into the subject once it was focused", async () => {
    api.save.mockClear();
    renderModal();

    await userEvent.click(
      screen.getByRole("textbox", { name: "email_templates.subject" }),
    );
    await userEvent.click(variableTag());
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    expect(savedData().subject?.match(/\{\{ user\.first_name \}\}/g)).toHaveLength(2);
    expect(savedData().body_html).toBe(DETAIL.body_html);
  });

  it("inserts a variable from the keyboard", async () => {
    api.save.mockClear();
    renderModal();

    variableTag().focus();
    await userEvent.keyboard("{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    expect(savedData().body_html).toBe(
      "<p>{{ user.first_name }}Dein Abo.</p><p><br></p><p>Grüße</p>",
    );
  });
});
