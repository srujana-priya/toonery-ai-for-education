import { apiRequest } from "./client.js";

export const courseApi = {
  getCourses: async (options = {}) => (await apiRequest("/courses", options)).courses,
  getCourse: async (courseId, options = {}) => apiRequest(`/courses/${encodeURIComponent(courseId)}`, options),
};
