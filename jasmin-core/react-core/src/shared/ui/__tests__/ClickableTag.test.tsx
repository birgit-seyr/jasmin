import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import ClickableTag from "../ClickableTag";

describe("ClickableTag", () => {
  it("is a button reached with Tab and pressed with a click, Enter or Space", async () => {
    const onClick = vi.fn();
    const user = userEvent.setup();
    render(<ClickableTag onClick={onClick}>{"{member}"}</ClickableTag>);

    await user.tab();
    expect(screen.getByRole("button", { name: "{member}" })).toHaveFocus();

    await user.keyboard("{Enter}");
    await user.keyboard(" ");
    await user.click(screen.getByRole("button", { name: "{member}" }));

    expect(onClick).toHaveBeenCalledTimes(3);
  });
});
