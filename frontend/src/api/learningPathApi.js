import { apiRequest } from "./client.js";

export const learningPathApi = {
  getStudentLearningPaths: async (studentId, options = {}) => (await apiRequest(`/students/${encodeURIComponent(studentId)}/learning-paths`, options)).learning_paths,
  getLearningPath: async (pathId, options = {}) => apiRequest(`/learning-paths/${encodeURIComponent(pathId)}`, options),
};
