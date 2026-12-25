import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AssessmentPage from "./AssessmentPage.jsx";

const state = vi.hoisted(() => ({ current: {} }));
vi.mock("../hooks/useAssessment.js", () => ({ useAssessment: () => state.current }));

function mount() {
  return render(<MemoryRouter initialEntries={["/app/lessons/LES_000001/assessment"]}><Routes>
    <Route path="/app/lessons/:lessonId/assessment" element={<AssessmentPage />} />
    <Route path="/app/attempts/:attemptId" element={<h1>Result destination</h1>} />
  </Routes></MemoryRouter>);
}

beforeEach(() => {
  state.current = {
    lesson: { lesson_id: "LES_000001", title: "Stacks", level: 1 },
    assessment: { assessment: { assessment_id: "ASM_000001", title: "Stack Assessment", instructions: "Answer all five.", total_questions: 5, status: "READY" }, questions: [
      { question_id: "QUE_000001", question_type: "MCQ", question_text: "What is on top?", options: ["A", "B"], marks: 1 },
    ] },
    attempt: { attempt: { attempt_id: "ATT_000001", status: "IN_PROGRESS" } },
    loading: false, busy: false, error: "", prepare: vi.fn(), start: vi.fn(), submit: vi.fn().mockResolvedValue({ attempt: { attempt_id: "ATT_000001", status: "COMPLETED" } }),
  };
});

describe("AssessmentPage", () => {
  it("collects answers and submits them before navigating to results", async () => {
    mount();
    fireEvent.click(screen.getByLabelText("B"));
    const submit = screen.getByRole("button", { name: "Submit answers" });
    expect(submit).toBeEnabled();
    fireEvent.click(submit);
    expect(await screen.findByRole("heading", { name: "Result destination" })).toBeInTheDocument();
    expect(state.current.submit).toHaveBeenCalledWith([{ question_id: "QUE_000001", student_answer: "B" }]);
  });

  it("shows loading, empty lesson error, and backend errors accessibly", () => {
    state.current = { ...state.current, loading: true };
    const view = mount();
    expect(screen.getByRole("status")).toHaveTextContent(/loading lesson assessment/i);
    state.current = { ...state.current, loading: false, lesson: null, error: "The lesson is unavailable." };
    view.rerender(<MemoryRouter initialEntries={["/app/lessons/LES_000001/assessment"]}><Routes><Route path="/app/lessons/:lessonId/assessment" element={<AssessmentPage />} /></Routes></MemoryRouter>);
    expect(screen.getByRole("alert")).toHaveTextContent("The lesson is unavailable.");
  });
});
