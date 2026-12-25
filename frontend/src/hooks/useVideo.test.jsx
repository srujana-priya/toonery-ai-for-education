import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { videoApi } from "../api/videoApi.js";
import { useVideo } from "./useVideo.js";

vi.mock("../api/videoApi.js", () => ({ videoApi: {
  createVideoGeneration: vi.fn(), getVideoStatus: vi.fn(), getGenerationJob: vi.fn(),
} }));
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks(); });

describe("useVideo", () => {
  it("loads a saved job and polls server status until a terminal state", async () => {
    vi.useFakeTimers();
    videoApi.getVideoStatus.mockResolvedValue({ generation_job_id: "JOB_000001", status: "QUEUED" });
    videoApi.getGenerationJob.mockResolvedValueOnce({ generation_job_id: "JOB_000001", status: "RENDERING_SCENES", progress_percent: 62 }).mockResolvedValueOnce({ generation_job_id: "JOB_000001", status: "COMPLETED", progress_percent: 100 });
    const { result } = renderHook(() => useVideo("LES_000001"));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
    expect(result.current.job.status).toBe("RENDERING_SCENES");
    expect(result.current.job.progress_percent).toBe(62);
    expect(videoApi.getGenerationJob).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(result.current.job.status).toBe("COMPLETED");
    await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
    expect(videoApi.getGenerationJob).toHaveBeenCalledTimes(2);
  });

  it("reports no prior video distinctly from an API error", async () => {
    const missing = Object.assign(new Error("No video generation request exists."), { status: 404, code: "VIDEO_NOT_FOUND" });
    videoApi.getVideoStatus.mockRejectedValue(missing);
    const { result } = renderHook(() => useVideo("LES_000001"));
    await waitFor(() => expect(result.current.empty).toBe(true));
    expect(result.current.error).toBe("");
  });

  it("starts generation and retains the server failure state", async () => {
    videoApi.getVideoStatus.mockRejectedValue(Object.assign(new Error("missing"), { status: 404, code: "VIDEO_NOT_FOUND" }));
    videoApi.createVideoGeneration.mockResolvedValue({ generation_job_id: "JOB_000002", status: "QUEUED", progress_percent: 0 });
    videoApi.getGenerationJob.mockResolvedValue({ generation_job_id: "JOB_000002", status: "FAILED", progress_percent: 10, error_message: "VIDEO_GENERATION_FAILED" });
    const { result } = renderHook(() => useVideo("LES_000001"));
    await waitFor(() => expect(result.current.empty).toBe(true));
    await act(async () => { await result.current.create(1); });
    expect(videoApi.createVideoGeneration).toHaveBeenCalledWith("LES_000001", 1);
    expect(result.current.job.status).toBe("FAILED");
    expect(result.current.job.error_message).toBe("VIDEO_GENERATION_FAILED");
  });

  it("reconnects to an active job after a duplicate-active response", async () => {
    videoApi.getVideoStatus
      .mockRejectedValueOnce(Object.assign(new Error("missing"), { status: 404, code: "VIDEO_NOT_FOUND" }))
      .mockResolvedValueOnce({ generation_job_id: "JOB_000003", status: "PLANNING" });
    videoApi.createVideoGeneration.mockRejectedValue(Object.assign(new Error("active"), { status: 409, code: "ACTIVE_VIDEO_JOB_EXISTS" }));
    videoApi.getGenerationJob.mockResolvedValue({ generation_job_id: "JOB_000003", status: "PLANNING", progress_percent: 8 });
    const { result } = renderHook(() => useVideo("LES_000001"));
    await waitFor(() => expect(result.current.empty).toBe(true));
    await act(async () => { await result.current.create(); });
    expect(result.current.notice).toMatch(/already active/i);
    expect(result.current.job.status).toBe("PLANNING");
    expect(videoApi.createVideoGeneration).toHaveBeenCalledTimes(1);
  });
});
