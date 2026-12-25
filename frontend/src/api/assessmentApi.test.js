import { afterEach, describe, expect, it, vi } from "vitest";
import { assessmentApi } from "./assessmentApi.js";

afterEach(() => vi.unstubAllGlobals());

function response(data, status = 200) {
  return { ok: status < 400, status, json: async () => ({ success: status < 400, data, error: status < 400 ? null : { code: "FORBIDDEN", message: "Not available." } }) };
}

describe("assessmentApi", () => {
  it("creates a student assessment without a level and preserves session credentials", async () => {
    const fetch = vi.fn().mockResolvedValue(response({ assessment_id: "ASM_000001" }, 201));
    vi.stubGlobal("fetch", fetch);
    await assessmentApi.createAssessment("LES_000001");
    expect(fetch).toHaveBeenCalledWith("/api/lessons/LES_000001/assessment", expect.objectContaining({ method: "POST", credentials: "include", body: undefined }));
  });

  it("sends an explicit level for a global lesson and submits only answers", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response({ assessment_id: "ASM_000001" }, 201)).mockResolvedValueOnce(response({ status: "COMPLETED" }));
    vi.stubGlobal("fetch", fetch);
    await assessmentApi.createAssessment("LES_000001", 2);
    await assessmentApi.submitAssessment("ATT_000001", [{ question_id: "QUE_000001", student_answer: "A" }]);
    expect(fetch.mock.calls[0][1].body).toBe(JSON.stringify({ level: 2 }));
    expect(fetch.mock.calls[1][1].body).toBe(JSON.stringify({ answers: [{ question_id: "QUE_000001", student_answer: "A" }] }));
    expect(fetch.mock.calls.every(([, options]) => options.credentials === "include")).toBe(true);
  });

  it("preserves authorization errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(null, 403)));
    await expect(assessmentApi.getAssessment("ASM_000009")).rejects.toMatchObject({ status: 403, code: "FORBIDDEN" });
  });
});
