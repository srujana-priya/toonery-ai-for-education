import { apiRequest } from "./client.js";

export const recommendationApi = {
  getStudentRecommendations(studentId) {
    return apiRequest(`/students/${encodeURIComponent(studentId)}/recommendations`);
  },
  completeRecommendation(recommendationId) {
    return apiRequest(`/recommendations/${encodeURIComponent(recommendationId)}/complete`, { method: "POST" });
  },
};
