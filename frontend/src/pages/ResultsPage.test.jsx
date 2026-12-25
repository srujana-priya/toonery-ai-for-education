import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import ResultsPage from "./ResultsPage.jsx";

vi.mock("../api/assessmentApi.js", () => ({ assessmentApi: { getAttempt: vi.fn() } }));
afterEach(() => vi.clearAllMocks());

function mount() { return render(<MemoryRouter initialEntries={["/app/attempts/ATT_000001"]}><Routes><Route path="/app/attempts/:attemptId" element={<ResultsPage />} /></Routes></MemoryRouter>); }

describe("ResultsPage", () => {
  it("renders server-calculated result and evaluated feedback", async () => {
    const { assessmentApi } = await import("../api/assessmentApi.js");
    assessmentApi.getAttempt.mockResolvedValue({
      attempt: { attempt_id: "ATT_000001", status: "COMPLETED", attempt_number: 1, score: 4, percentage: 80 },
      assessment: { title: "Stacks", lesson_id: "LES_000001" },
      answers: [{ answer_id: "ANS_000001", question_id: "QUE_000001", question_text: "What is on top?", student_answer: "B", correct_answer: "B", explanation: "The top changes after push.", feedback: "Correct.", score: 1, marks: 1, is_correct: true }],
    });
    mount();
    expect(await screen.findByRole("heading", { name: "4 points" })).toBeInTheDocument();
    expect(screen.getByText(/The top changes after push/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Try again" })).toHaveAttribute("href", "/app/lessons/LES_000001/assessment");
  });
});
