import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LessonPage from "./LessonPage.jsx";
import { lessonApi } from "../api/lessonApi.js";

vi.mock("../api/lessonApi.js", () => ({
  lessonApi: {
    getLesson: vi.fn(),
    personalizeCurriculumLesson: vi.fn(),
  },
}));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));
vi.mock("../components/lesson/LessonProgress.jsx", () => ({ default: () => <div>Progress panel</div> }));

const globalLesson = {
  lesson_id: "LES_000001", source_curriculum_lesson_id: null, student_id: null,
  learning_path_id: "LP_000001", topic: "Stacks", level: null, title: "Stacks",
  objective: null, lesson_json: null, status: null,
};
const derivative = {
  lesson_id: "LES_000070", source_curriculum_lesson_id: "LES_000001", student_id: "STU_000001",
  learning_path_id: null, topic: "Stacks", level: 2, title: "Stacks at level 2",
  objective: "Understand stacks.",
  lesson_json: { explanation: "Items are added and removed at the top.", prerequisites: [], concepts: [], examples: [], important_points: [] },
  status: "GENERATED",
};

describe("LessonPage curriculum personalization", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lets a student choose a level and opens the returned private lesson", async () => {
    lessonApi.getLesson.mockResolvedValueOnce(globalLesson).mockResolvedValue(derivative);
    lessonApi.personalizeCurriculumLesson.mockResolvedValue({
      source_curriculum_lesson_id: "LES_000001", reused_existing: false, lesson: derivative,
    });
    render(<MemoryRouter initialEntries={["/app/lessons/LES_000001"]}>
      <Routes><Route path="/app/lessons/:lessonId" element={<LessonPage />} /></Routes>
    </MemoryRouter>);

    expect(await screen.findByText("Choose a learning level to prepare your private lesson theory.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Learning level"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Open my lesson" }));

    await waitFor(() => expect(lessonApi.personalizeCurriculumLesson).toHaveBeenCalledWith("LES_000001", 2));
    expect(await screen.findByText("Items are added and removed at the top.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Take assessment" })).toHaveAttribute("href", "/app/lessons/LES_000070/assessment");
    expect(screen.getByRole("link", { name: "Open video" })).toHaveAttribute("href", "/app/lessons/LES_000070/video");
  });

  it("reports a failed preparation and keeps the student on a retryable curriculum page", async () => {
    lessonApi.getLesson.mockResolvedValue(globalLesson);
    lessonApi.personalizeCurriculumLesson.mockRejectedValue(new Error("Lesson generation is temporarily unavailable."));
    render(<MemoryRouter initialEntries={["/app/lessons/LES_000001"]}>
      <Routes><Route path="/app/lessons/:lessonId" element={<LessonPage />} /></Routes>
    </MemoryRouter>);

    fireEvent.click(await screen.findByRole("button", { name: "Open my lesson" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Lesson generation is temporarily unavailable.");
    expect(screen.getByRole("button", { name: "Open my lesson" })).toBeEnabled();
  });

  it("uses a derivative's source when changing levels and does not personalize ad-hoc lessons", async () => {
    const alternate = { ...derivative, lesson_id: "LES_000071", level: 3, title: "Stacks at level 3" };
    lessonApi.getLesson.mockResolvedValueOnce(derivative).mockResolvedValue(alternate);
    lessonApi.personalizeCurriculumLesson.mockResolvedValue({
      source_curriculum_lesson_id: "LES_000001", reused_existing: true, lesson: alternate,
    });
    render(<MemoryRouter initialEntries={["/app/lessons/LES_000070"]}>
      <Routes><Route path="/app/lessons/:lessonId" element={<LessonPage />} /></Routes>
    </MemoryRouter>);

    fireEvent.change(await screen.findByLabelText("Learning level"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Change level" }));
    await waitFor(() => expect(lessonApi.personalizeCurriculumLesson).toHaveBeenCalledWith("LES_000001", 3));
    expect(await screen.findByText("Stacks at level 3")).toBeInTheDocument();
  });
});
