import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import AssessmentHistoryPage from "./AssessmentHistoryPage.jsx";

vi.mock("../api/assessmentApi.js", () => ({ assessmentApi: { getAssessmentHistory: vi.fn() } }));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));
afterEach(() => vi.clearAllMocks());

function mount() {
  return render(<MemoryRouter><AssessmentHistoryPage /></MemoryRouter>);
}

describe("AssessmentHistoryPage", () => {
  it("renders the empty state when the student has no attempts", async () => {
    const { assessmentApi } = await import("../api/assessmentApi.js");
    assessmentApi.getAssessmentHistory.mockResolvedValue([]);
    mount();
    expect(await screen.findByText(/No assessment attempts yet/)).toBeInTheDocument();
  });

  it("renders a safe API error", async () => {
    const { assessmentApi } = await import("../api/assessmentApi.js");
    assessmentApi.getAssessmentHistory.mockRejectedValue(new Error("History unavailable."));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent("History unavailable.");
  });
});
