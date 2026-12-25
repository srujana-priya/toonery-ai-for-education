import { apiRequest } from "./client.js";

export const assessmentApi = {
  createAssessment: (lessonId, level) => apiRequest(
    `/lessons/${encodeURIComponent(lessonId)}/assessment`,
    { method: "POST", ...(level == null ? {} : { body: { level } }) },
  ),
  getAssessment: (assessmentId) => apiRequest(`/assessments/${encodeURIComponent(assessmentId)}`),
  startAssessment: (assessmentId) => apiRequest(`/assessments/${encodeURIComponent(assessmentId)}/attempts`, { method: "POST" }),
  submitAssessment: (attemptId, answers) => apiRequest(`/attempts/${encodeURIComponent(attemptId)}/submit`, { method: "POST", body: { answers } }),
  getAttempt: (attemptId) => apiRequest(`/attempts/${encodeURIComponent(attemptId)}`),
  getAssessmentHistory: async (studentId) => {
    const data = await apiRequest(`/students/${encodeURIComponent(studentId)}/assessments/history`);
    return data.attempts;
  },
};
