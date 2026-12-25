import { apiMediaUrl, apiRequest } from "./client.js";

export const videoApi = {
  createVideoGeneration: (lessonId, level) => apiRequest(
    `/lessons/${encodeURIComponent(lessonId)}/video`,
    { method: "POST", ...(level == null ? {} : { body: { level } }) },
  ),
  getVideoStatus: (lessonId, options = {}) => apiRequest(
    `/lessons/${encodeURIComponent(lessonId)}/video`, options,
  ),
  getGenerationJob: (jobId, options = {}) => apiRequest(
    `/generation-jobs/${encodeURIComponent(jobId)}`, options,
  ),
  getVideoMediaUrl: (lessonId) => apiMediaUrl(
    `/lessons/${encodeURIComponent(lessonId)}/video/media`,
  ),
  getSubtitlesUrl: (lessonId) => apiMediaUrl(
    `/lessons/${encodeURIComponent(lessonId)}/video/subtitles`,
  ),
};
