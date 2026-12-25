const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, { status = 0, code = "NETWORK_ERROR" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export async function apiRequest(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const hasBody = options.body !== undefined && options.body !== null;
  if (hasBody && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      credentials: "include",
      body: hasBody && typeof options.body !== "string" ? JSON.stringify(options.body) : options.body,
    });
  } catch {
    throw new ApiError("The WH server could not be reached.");
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    if (response.ok) throw new ApiError("The server returned an unreadable response.", { status: response.status });
  }
  if (!response.ok || payload?.success === false) {
    const error = payload?.error || payload?.detail || {};
    throw new ApiError(
      typeof error.message === "string" ? error.message : "The request could not be completed.",
      { status: response.status, code: typeof error.code === "string" ? error.code : "REQUEST_FAILED" },
    );
  }
  return payload?.data;
}

export function apiMediaUrl(path) {
  return `${API_BASE_URL}${path}`;
}
