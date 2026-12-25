import { apiRequest } from "./client.js";

export const knowledgeApi = {
  getStudentKnowledge: async (studentId) => {
    const data = await apiRequest(`/students/${encodeURIComponent(studentId)}/knowledge`);
    return data.knowledge;
  },
  getWeakConcepts: async (studentId) => {
    const data = await apiRequest(`/students/${encodeURIComponent(studentId)}/knowledge/weak`);
    return data.knowledge;
  },
  getStudentKnowledgeGraph: (studentId) => apiRequest(
    `/students/${encodeURIComponent(studentId)}/knowledge/graph`,
  ),
};
