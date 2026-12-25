import { afterEach, describe, expect, it, vi } from "vitest";
import { knowledgeApi } from "./knowledgeApi.js";

afterEach(() => vi.unstubAllGlobals());

describe("knowledgeApi", () => {
  it("requests the authenticated graph route and unwraps the standard envelope", async () => {
    const graph = { nodes: [], edges: [] };
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ success: true, data: graph, error: null }) });
    vi.stubGlobal("fetch", fetchMock);
    await expect(knowledgeApi.getStudentKnowledgeGraph("STU_000001")).resolves.toEqual(graph);
    expect(fetchMock).toHaveBeenCalledWith("/api/students/STU_000001/knowledge/graph", expect.objectContaining({ credentials: "include" }));
  });

  it("keeps server authorization failures as API errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403, json: async () => ({ success: false, error: { code: "FORBIDDEN", message: "Not available." } }) }));
    await expect(knowledgeApi.getStudentKnowledgeGraph("STU_000002")).rejects.toMatchObject({ status: 403, code: "FORBIDDEN" });
  });
});
