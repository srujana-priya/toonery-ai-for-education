import { apiRequest } from "./client.js";

export const authApi = {
  getCurrentStudent: () => apiRequest("/students/me"),
  login: (credentials) => apiRequest("/auth/login", { method: "POST", body: credentials }),
  register: (details) => apiRequest("/auth/register", { method: "POST", body: details }),
  logout: () => apiRequest("/auth/logout", { method: "POST" }),
};
