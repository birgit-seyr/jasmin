import { render, screen } from "@testing-library/react";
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

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

import ReadOnlyReportTable, {
  type ReadOnlyReportTableProps,
} from "../ReadOnlyReportTable";

interface Row {
  id: string;
  name: string;
}

const CARROTS: Row = { id: "1", name: "Carrots" };

const LOAD_FAILED = "table.load_failed_title";
const NO_DATA = "table.no_data";

function renderTable(props: Partial<ReadOnlyReportTableProps<Row>> = {}) {
  return render(
    <ReadOnlyReportTable<Row>
      columns={[{ title: "Name", dataIndex: "name" }]}
      dataSource={[]}
      rowKey="id"
      pagination={false}
      {...props}
    />,
  );
}

describe("ReadOnlyReportTable load failure", () => {
  it("says the load failed instead of that there is no data, and retries on click", async () => {
    const onRetry = vi.fn();
    renderTable({ loadError: true, onRetry });

    expect(screen.getByText(LOAD_FAILED)).toBeInTheDocument();
    expect(screen.queryByText(NO_DATA)).not.toBeInTheDocument();
    // Nor does AntD's own empty state take the text's place.
    expect(document.querySelector(".ant-empty")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["emptyText", { emptyText: "Nothing here" }],
    ["locale", { locale: { emptyText: "Nothing here" } }],
  ])("leaves out the page's own empty text given as %s", (_prop, props) => {
    const { unmount } = renderTable(props);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    unmount();

    renderTable({ ...props, loadError: true, onRetry: vi.fn() });

    expect(screen.getByText(LOAD_FAILED)).toBeInTheDocument();
    expect(screen.queryByText("Nothing here")).not.toBeInTheDocument();
  });

  it("keeps the rows it still has below the banner", () => {
    renderTable({ dataSource: [CARROTS], loadError: true, onRetry: vi.fn() });

    expect(screen.getByText(LOAD_FAILED)).toBeInTheDocument();
    expect(screen.getByText("Carrots")).toBeInTheDocument();
  });

  it("shows the spinner without the banner while the retry is loading", () => {
    renderTable({ loading: true, loadError: true, onRetry: vi.fn() });

    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
    expect(document.querySelector(".ant-spin-spinning")).not.toBeNull();
  });

  it("says there is no data when an empty list has loaded", () => {
    renderTable();

    expect(screen.getByText(NO_DATA)).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});
