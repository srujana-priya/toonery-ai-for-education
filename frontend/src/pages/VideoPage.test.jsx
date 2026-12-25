import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import VideoPage from "./VideoPage.jsx";

const hookState = vi.hoisted(() => ({ current: {} }));
vi.mock("../hooks/useVideo.js", () => ({ useVideo: () => hookState.current }));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));
vi.mock("../api/progressApi.js", () => ({ progressApi: { updateLessonProgress: vi.fn().mockResolvedValue({}) } }));
vi.mock("../api/lessonApi.js", () => ({ lessonApi: { getLesson: vi.fn().mockResolvedValue({ lesson_id: "LES_000001", title: "Stacks", level: 1 }) } }));

beforeEach(async () => {
  const { lessonApi } = await import("../api/lessonApi.js");
  lessonApi.getLesson.mockResolvedValue({ lesson_id: "LES_000001", title: "Stacks", level: 1 });
});

function mount() { return render(<MemoryRouter initialEntries={["/app/lessons/LES_000001/video"]}><Routes><Route path="/app/lessons/:lessonId/video" element={<VideoPage />} /></Routes></MemoryRouter>); }

describe("VideoPage", () => {
  it("uses protected media and subtitle routes only after completion", async () => {
    hookState.current = { job: { generation_job_id: "JOB_000001", status: "COMPLETED", progress_percent: 100 }, empty: false, loading: false, submitting: false, error: "", notice: "", create: vi.fn(), refresh: vi.fn() };
    mount();
    const player = await screen.findByLabelText("Video lesson: Stacks");
    expect(player).toHaveAttribute("src", "/api/lessons/LES_000001/video/media");
    expect(screen.getByRole("link", { name: /download subtitles/i })).toHaveAttribute("href", "/api/lessons/LES_000001/video/subtitles");
  });

  it("records playback completion only after the player reaches the end", async () => {
    const { progressApi } = await import("../api/progressApi.js");
    hookState.current = { job: { generation_job_id: "JOB_000001", status: "COMPLETED", progress_percent: 100 }, empty: false, loading: false, submitting: false, error: "", notice: "", create: vi.fn(), refresh: vi.fn() };
    mount();
    fireEvent.ended(await screen.findByLabelText("Video lesson: Stacks"));
    await waitFor(() => expect(progressApi.updateLessonProgress).toHaveBeenCalledWith("STU_000001", "LES_000001", {
      video_watched: true, video_completed: true, assessment_completed: false, progress_percent: 50,
    }));
  });

  it("does not expose a player for an intermediate server status", () => {
    hookState.current = { job: { generation_job_id: "JOB_000001", status: "ASSEMBLING", progress_percent: 92 }, empty: false, loading: false, submitting: false, error: "", notice: "", create: vi.fn(), refresh: vi.fn() };
    mount();
    expect(screen.queryByLabelText("Video lesson: Stacks")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /download subtitles/i })).not.toBeInTheDocument();
  });

  it("renders an explicit empty state and a server error", () => {
    hookState.current = { job: null, empty: true, loading: false, submitting: false, error: "", notice: "", create: vi.fn(), refresh: vi.fn() };
    const { rerender } = mount();
    expect(screen.getByText("Ready when you are")).toBeInTheDocument();
    hookState.current = { ...hookState.current, empty: false, error: "The requested lesson is not available." };
    rerender(<MemoryRouter initialEntries={["/app/lessons/LES_000001/video"]}><Routes><Route path="/app/lessons/:lessonId/video" element={<VideoPage />} /></Routes></MemoryRouter>);
    expect(screen.getByRole("alert")).toHaveTextContent("The requested lesson is not available.");
  });
});
