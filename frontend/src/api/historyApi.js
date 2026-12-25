import { apiRequest } from "./client.js";

export const historyApi = {
  getHistory: (studentId, { limit = 20, offset = 0 } = {}) => apiRequest(
    `/students/${encodeURIComponent(studentId)}/history?limit=${limit}&offset=${offset}`,
  ),
};
