import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RecommendationsPage from "./RecommendationsPage.jsx";

vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));
vi.mock("../hooks/useRecommendations.js", () => ({ useRecommendations: vi.fn() }));
vi.mock("../api/recommendationApi.js", () => ({ recommendationApi: { completeRecommendation: vi.fn() } }));

const recommendations = [{ recommendation_id: "REC_000001", recommendation_type: "NEXT_LESSON", lesson_id: "LES_000001", lesson_title: "Arrays", concept_id: null, concept_name: null, reason: "Continue the path: Arrays is next.", priority: 5, status: "PENDING" }];
const retry = vi.fn();
const setRecommendations = vi.fn();
const getHook = async () => (await import("../hooks/useRecommendations.js")).useRecommendations;
function mount() { return render(<MemoryRouter><RecommendationsPage /></MemoryRouter>); }

beforeEach(async () => {
  vi.clearAllMocks();
  (await getHook()).mockReturnValue({ recommendations, setRecommendations, loading: false, error: "", retry });
});

describe("RecommendationsPage", () => {
  it("renders evidence explanation and navigates to the real lesson", () => {
    mount();
    expect(screen.getByRole("heading", { name: "Recommendations" })).toBeInTheDocument();
    expect(screen.getByText("Continue the path: Arrays is next.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open recommended lesson" })).toHaveAttribute("href", "/app/lessons/LES_000001");
    expect(screen.getByText("PENDING")).toBeInTheDocument();
  });

  it("provides empty, loading, API error and retry states", async () => {
    const useRecommendations = await getHook();
    useRecommendations.mockReturnValueOnce({ recommendations: [], loading: true, error: "", retry, setRecommendations });
    const first = mount();
    expect(screen.getByRole("status")).toHaveTextContent("Loading recommendations");
    first.unmount();
    useRecommendations.mockReturnValueOnce({ recommendations: [], loading: false, error: "", retry, setRecommendations });
    mount();
    expect(screen.getByText(/No learning action is recommended yet/)).toBeInTheDocument();
  });

  it("surfaces retrieval errors and lets the student retry", async () => {
    const useRecommendations = await getHook();
    useRecommendations.mockReturnValue({ recommendations: [], loading: false, error: "Recommendations unavailable.", retry, setRecommendations });
    mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Recommendations unavailable.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("completes an owned recommendation through the API", async () => {
    const { recommendationApi } = await import("../api/recommendationApi.js");
    recommendationApi.completeRecommendation.mockResolvedValue({ recommendation_id: "REC_000001", status: "COMPLETED" });
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Mark action done" }));
    await waitFor(() => expect(recommendationApi.completeRecommendation).toHaveBeenCalledWith("REC_000001"));
    expect(setRecommendations).toHaveBeenCalledWith(expect.any(Function));
  });
});
