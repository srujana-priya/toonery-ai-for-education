import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "./ProgressPage.jsx";

vi.mock("../api/progressApi.js", () => ({ progressApi: { getStudentProgress: vi.fn() } }));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));

beforeEach(() => vi.clearAllMocks());

describe("ProgressPage", () => {
  it("renders backend summary values without recomputing them", async () => {
    const { progressApi } = await import("../api/progressApi.js");
    progressApi.getStudentProgress.mockResolvedValue({ student_id: "STU_000001", completed_lessons: 2, available_lessons: 64, completion_percent: 3.1, completed_assessments: 1, available_assessments: 3, assessment_completion_percent: 33.3, completed_attempts: 2, in_progress_attempts: 1, completed_videos: 1 });
    render(<ProgressPage />);
    expect(await screen.findByText("2 / 64")).toBeInTheDocument();
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    expect(screen.getByText("33.3% of prepared assessments")).toBeInTheDocument();
  });

  it("handles a student with no available lessons", async () => {
    const { progressApi } = await import("../api/progressApi.js");
    progressApi.getStudentProgress.mockResolvedValue({ available_lessons: 0 });
    render(<ProgressPage />);
    expect(await screen.findByText(/No lessons are currently available/)).toBeInTheDocument();
  });

  it("shows a retryable error", async () => {
    const { progressApi } = await import("../api/progressApi.js");
    progressApi.getStudentProgress.mockRejectedValue(new Error("Progress unavailable."));
    render(<ProgressPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Progress unavailable.");
  });
});
