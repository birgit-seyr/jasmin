import { describe, expect, it } from "vitest";

import { loadStateOf } from "../loadState";

const loaded = { data: [], isError: false };
const loading = { data: undefined, isError: false };
const failed = { data: undefined, isError: true };
const failedRefetch = { data: [], isError: true };

describe("loadStateOf", () => {
  it.each([
    ["every query has its data", [loaded, loaded], "loaded"],
    ["one is still loading", [loaded, loading], "loading"],
    ["one failed", [loaded, failed], "failed"],
    ["one failed while another is still loading", [loading, failed], "failed"],
    ["a refetch failed and the data is still there", [failedRefetch], "loaded"],
  ] as const)("when %s", (_case, queries, state) => {
    expect(loadStateOf(...queries)).toBe(state);
  });
});
