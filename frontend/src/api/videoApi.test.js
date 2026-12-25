import { afterEach, describe, expect, it, vi } from "vitest";
import { videoApi } from "./videoApi.js";

afterEach(() => vi.unstubAllGlobals());

describe("videoApi", () => {
  it("starts generation with the optional explicit level and session cookie credentials", async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, status: 201, json: async () => ({ success: true, data: { generation_job_id: "JOB_000001", status: "QUEUED" }, error: null }) });
    vi.stubGlobal("fetch", fetch);
    await videoApi.createVideoGeneration("LES_000001", 2);
    expect(fetch).toHaveBeenCalledWith("/api/lessons/LES_000001/video", expect.objectContaining({ method: "POST", credentials: "include", body: JSON.stringify({ level: 2 }) }));
  });

  it("preserves backend request errors for the UI", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403, json: async () => ({ success: false, error: { code: "FORBIDDEN", message: "The requested lesson is not available." } }) }));
    await expect(videoApi.createVideoGeneration("LES_000003", 1)).rejects.toMatchObject({ status: 403, code: "FORBIDDEN" });
  });
});
