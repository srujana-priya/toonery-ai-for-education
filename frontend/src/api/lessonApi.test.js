import { beforeEach, describe, expect, it, vi } from "vitest";
import { lessonApi } from "./lessonApi.js";

describe("lessonApi.generateLesson", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("posts only the documented learning request and uses the shared session client", async () => {
    const generated = { lesson_id: "LES_000001", student_id: "STU_000001", topic: "Trees", level: 1, title: "Tree Basics", objective: "Learn trees.", status: "GENERATED" };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ success: true, data: generated, error: null }),
    });
    const result = await lessonApi.generateLesson({ topic: "Trees", level: 1, student_input: null, notes: null });
    expect(fetchMock).toHaveBeenCalledWith("/api/lessons/generate", expect.objectContaining({
      method: "POST",
      credentials: "include",
      body: JSON.stringify({ topic: "Trees", level: 1, student_input: null, notes: null }),
    }));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).not.toHaveProperty("student_id");
    expect(result).toEqual(generated);
  });

  it("posts curriculum personalization with only a level through the session client", async () => {
    const personalized = {
      source_curriculum_lesson_id: "LES_000001",
      reused_existing: true,
      lesson: { lesson_id: "LES_000070", student_id: "STU_000001", level: 2 },
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ success: true, data: personalized, error: null }),
    });
    const result = await lessonApi.personalizeCurriculumLesson("LES_000001", 2);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/curriculum-lessons/LES_000001/personalize",
      expect.objectContaining({ method: "POST", credentials: "include", body: JSON.stringify({ level: 2 }) }),
    );
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).not.toHaveProperty("student_id");
    expect(result).toEqual(personalized);
  });
});
