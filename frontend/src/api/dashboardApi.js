import { apiRequest } from "./client.js";

export const dashboardApi = {
  getDashboard(studentId) {
    return apiRequest(`/students/${encodeURIComponent(studentId)}/dashboard`);
  },
};
