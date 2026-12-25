import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "./DashboardPage.jsx";

vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001", name: "Learner" } }) }));
vi.mock("../hooks/useDashboard.js", () => ({ useDashboard: vi.fn() }));
vi.mock("../api/recommendationApi.js", () => ({ recommendationApi: { completeRecommendation: vi.fn() } }));

const dashboard = {
  progress: { completed_lessons: 1, available_lessons: 64, completion_percent: 1.6, completed_assessments: 1, available_assessments: 1, assessment_completion_percent: 100, completed_attempts: 1, in_progress_attempts: 0, completed_videos: 0 },
  courses: [{ course_id: "CRS_000001", title: "Data Structures" }],
  learning_paths: [{ learning_path_id: "LP_000001", title: "Data Structures path", course_title: "Data Structures", total_required_lessons: 64, completed_required_lessons: 1, completion_percent: 1.6, next_lesson: { lesson_id: "LES_000002", title: "Arrays", sequence_number: 2 } }],
  current_learning: { course_title: "Data Structures", lesson_id: "LES_000002", lesson_title: "Arrays", state: "NEXT" },
  recent_activity: [{ history_id: "HIS_000001", activity_type: "ASSESSMENT_ATTEMPT_COMPLETED", entity_type: "ATTEMPT", entity_id: "ATT_000001", details: { percentage: 80 }, created_at: "2026-10-29T10:00:00Z" }],
  knowledge_summary: { UNKNOWN: 0, WEAK: 1, DEVELOPING: 0, STRONG: 0, MASTERED: 0, tracked_concepts: 1 },
  recommendations: [{ recommendation_id: "REC_000001", recommendation_type: "REVIEW", lesson_id: "LES_000001", lesson_title: "Stack basics", concept_id: "CON_000001", concept_name: "Stack", reason: "Your recorded mastery is 20%; review Stack basics.", priority: 3, status: "PENDING" }],
};

const retry = vi.fn();
const setDashboard = vi.fn();
const useDashboardMock = async () => (await import("../hooks/useDashboard.js")).useDashboard;
function mount() { return render(<MemoryRouter><DashboardPage /></MemoryRouter>); }

beforeEach(async () => {
  vi.clearAllMocks();
  (await useDashboardMock()).mockReturnValue({ dashboard, savedLessons: [], loading: false, error: "", retry, setDashboard });
});

describe("DashboardPage", () => {
  it("shows aggregate persisted data, curriculum links and recommendation reasons", () => {
    mount();
    expect(screen.getByRole("heading", { name: "Welcome, Learner" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create a lesson" })).toHaveAttribute("href", "/app/lessons/new");
    expect(screen.getByText("1 / 64")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Next required: Arrays" })).toHaveAttribute("href", "/app/lessons/LES_000002");
    expect(screen.getByText(/Your recorded mastery is 20%/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Manage recommendations" })).toHaveAttribute("href", "/app/recommendations");
    expect(screen.getByRole("link", { name: "View all history" })).toHaveAttribute("href", "/app/history");
  });

  it("shows loading, retryable error and empty values", async () => {
    const useDashboard = await useDashboardMock();
    useDashboard.mockReturnValueOnce({ loading: true, error: "", retry, dashboard: null, savedLessons: [], setDashboard });
    const first = mount();
    expect(screen.getByRole("status")).toHaveTextContent("Loading your dashboard");
    first.unmount();
    useDashboard.mockReturnValueOnce({ loading: false, error: "Dashboard unavailable.", retry, dashboard: null, savedLessons: [], setDashboard });
    mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Dashboard unavailable.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("offers a completion action for a pending recommendation", () => {
    mount();
    expect(screen.getByRole("button", { name: "Mark action done" })).toBeInTheDocument();
  });

  it("uses the backend completion result and keeps dashboard state authoritative", async () => {
    const { recommendationApi } = await import("../api/recommendationApi.js");
    recommendationApi.completeRecommendation.mockResolvedValue({ recommendation_id: "REC_000001", status: "COMPLETED" });
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Mark action done" }));
    await waitFor(() => expect(recommendationApi.completeRecommendation).toHaveBeenCalledWith("REC_000001"));
    expect(setDashboard).toHaveBeenCalledWith(expect.any(Function));
  });
});
