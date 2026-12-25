import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AppRoutes from "../routes/AppRoutes.jsx";
import { lessonApi } from "../api/lessonApi.js";

const { useAuthMock } = vi.hoisted(() => ({ useAuthMock: vi.fn() }));
vi.mock("../api/lessonApi.js", () => ({ lessonApi: {
  generateLesson: vi.fn(),
  getLesson: vi.fn(),
  getStudentLessons: vi.fn(),
} }));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: useAuthMock }));
vi.mock("../components/lesson/LessonProgress.jsx", () => ({ default: () => null }));

function mount() {
  return render(<MemoryRouter initialEntries={["/app/lessons/new"]}><AppRoutes /></MemoryRouter>);
}

describe("CreateLessonPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthMock.mockReturnValue({
      student: { student_id: "STU_000001" }, isLoading: false, isAuthenticated: true,
      logout: vi.fn(), refresh: vi.fn(),
    });
  });

  it("submits the established request and opens the persisted lesson", async () => {
    lessonApi.generateLesson.mockResolvedValue({ lesson_id: "LES_000123" });
    lessonApi.getLesson.mockResolvedValue({
      lesson_id: "LES_000123", topic: "Stacks", level: 2, title: "Understanding Stacks",
      objective: "Understand stack behavior.", lesson_json: { explanation: "A stack is last in, first out." },
    });
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "  Stacks  " } });
    fireEvent.change(screen.getByLabelText("Learning level"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText(/What are you trying to understand/), { target: { value: "How push and pop work" } });
    fireEvent.change(screen.getByLabelText(/Anything else/), { target: { value: "Use a small example" } });
    expect(screen.getByRole("link", { name: "Create lesson" })).toHaveAttribute("href", "/app/lessons/new");
    fireEvent.click(screen.getByRole("button", { name: "Generate lesson" }));

    expect(await screen.findByRole("heading", { name: "Understanding Stacks" })).toBeInTheDocument();
    expect(lessonApi.generateLesson).toHaveBeenCalledWith({
      topic: "Stacks", level: 2, student_input: "How push and pop work", notes: "Use a small example",
    });
    expect(lessonApi.getLesson).toHaveBeenCalledWith("LES_000123");
  });

  it("allows a deliberate retry after an explicit provider failure", async () => {
    lessonApi.generateLesson.mockRejectedValueOnce(Object.assign(new Error("Lesson generation is temporarily unavailable."), {
      code: "AI_GENERATION_FAILED", status: 500,
    }));
    lessonApi.generateLesson.mockResolvedValueOnce({ lesson_id: "LES_000124" });
    lessonApi.getLesson.mockResolvedValue({ lesson_id: "LES_000124", topic: "Queues", level: 1, title: "Queue Basics", lesson_json: null });
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Queues" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate lesson" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    fireEvent.click(screen.getByRole("button", { name: "Try generation again" }));
    expect(await screen.findByRole("heading", { name: "Queue Basics" })).toBeInTheDocument();
    expect(lessonApi.generateLesson).toHaveBeenCalledTimes(2);
  });

  it("prevents resubmission when the request outcome is ambiguous", async () => {
    lessonApi.generateLesson.mockRejectedValueOnce(Object.assign(new Error("The WH server could not be reached."), {
      code: "NETWORK_ERROR", status: 0,
    }));
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Hash tables" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate lesson" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("may have been saved");
    expect(screen.getByRole("link", { name: "Check saved lessons" })).toHaveAttribute("href", "/app/dashboard");
    expect(screen.getByRole("button", { name: "Generate lesson" })).toBeDisabled();
    expect(lessonApi.generateLesson).toHaveBeenCalledTimes(1);
  });

  it("blocks immediate retry for an unclassified server error", async () => {
    lessonApi.generateLesson.mockRejectedValueOnce(Object.assign(new Error("The server could not confirm the request outcome."), {
      code: "INTERNAL_ERROR", status: 500,
    }));
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Binary trees" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate lesson" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("may have been saved");
    expect(screen.getByRole("button", { name: "Generate lesson" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Check saved lessons" })).toHaveAttribute("href", "/app/dashboard");
    expect(lessonApi.generateLesson).toHaveBeenCalledTimes(1);
  });

  it("disables the submit action while one request is still in flight", async () => {
    let resolveGeneration;
    lessonApi.generateLesson.mockImplementation(() => new Promise((resolve) => { resolveGeneration = resolve; }));
    lessonApi.getLesson.mockResolvedValue({ lesson_id: "LES_000125", topic: "Queues", level: 1, title: "Queue Basics", lesson_json: null });
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Queues" } });
    const button = screen.getByRole("button", { name: "Generate lesson" });
    fireEvent.click(button);
    expect(await screen.findByRole("status")).toHaveTextContent("generating and validating");
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(lessonApi.generateLesson).toHaveBeenCalledTimes(1);
    resolveGeneration({ lesson_id: "LES_000125" });
    expect(await screen.findByRole("heading", { name: "Queue Basics" })).toBeInTheDocument();
  });

  it("offers sign-in recovery for an expired session", async () => {
    const logout = vi.fn(async () => useAuthMock.mockReturnValue({
      student: null, isLoading: false, isAuthenticated: false, logout, refresh: vi.fn(),
    }));
    useAuthMock.mockReturnValue({ student: { student_id: "STU_000001" }, isLoading: false, isAuthenticated: true, logout, refresh: vi.fn() });
    lessonApi.generateLesson.mockRejectedValueOnce(Object.assign(new Error("Authentication is required."), {
      code: "UNAUTHORIZED", status: 401,
    }));
    mount();
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Hash tables" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate lesson" }));
    const signIn = await screen.findByRole("button", { name: "Sign in again" });
    expect(signIn).toBeInTheDocument();
    fireEvent.click(signIn);
    expect(logout).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
