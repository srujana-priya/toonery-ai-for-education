import { apiRequest } from "./client.js";

export const lessonApi = {
  generateLesson: (data) => apiRequest("/lessons/generate", { method: "POST", body: data }),
  personalizeCurriculumLesson: async (curriculumLessonId, level, options = {}) =>
    apiRequest(`/curriculum-lessons/${encodeURIComponent(curriculumLessonId)}/personalize`, {
      ...options,
      method: "POST",
      body: { level },
    }),
  getLesson: async (lessonId, options = {}) => {
    const data = await apiRequest(`/lessons/${encodeURIComponent(lessonId)}`, options);
    return data.lesson;
  },
  getStudentLessons: async (studentId, options = {}) => {
    const data = await apiRequest(`/students/${encodeURIComponent(studentId)}/lessons`, options);
    return data.lessons;
  },
};
