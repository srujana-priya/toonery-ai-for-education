import { apiRequest } from "./client.js";

export const progressApi = {
  getStudentProgress: (studentId) => apiRequest(`/students/${encodeURIComponent(studentId)}/progress`),
  getLessonProgress: (studentId, lessonId) => apiRequest(
    `/students/${encodeURIComponent(studentId)}/lessons/${encodeURIComponent(lessonId)}/progress`,
  ),
  updateLessonProgress: (studentId, lessonId, progressData) => apiRequest(
    `/students/${encodeURIComponent(studentId)}/lessons/${encodeURIComponent(lessonId)}/progress`,
    { method: "PUT", body: progressData },
  ),
};
