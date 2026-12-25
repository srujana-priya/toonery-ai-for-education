WH — FRONTEND API MAPPING

1. Rule

This document maps frontend operations to the backend API contracts.

The frontend must consume the API exactly as defined by "API_CONTRACTS.md".

The frontend must never create alternative API formats.

---

2. Authentication

LoginPage
    ↓
authApi.login()
    ↓
POST /auth/login

RegisterPage
    ↓
authApi.register()
    ↓
POST /auth/register

App logout
    ↓
authApi.logout()
    ↓
POST /auth/logout

Authenticated session:

wh_session

No JWT.

On application startup, session rehydration calls:

authApi.getCurrentStudent()
    ↓
GET /students/me

The backend derives the student exclusively from `wh_session`.

---

3. Student

Student-related pages
    ↓
studentApi

Student identity comes from the authenticated backend session.

The frontend must not use a client-supplied student ID to establish ownership.

studentApi.getStudent(studentId) → GET /students/{student_id}

---

4. Courses

CoursesPage
    ↓
courseApi.getCourses()

CourseDetailPage
    ↓
courseApi.getCourse(courseId) → GET /courses/{course_id}

CoursesPage: courseApi.getCourses() → GET /courses

---

5. Learning Paths

CourseDetailPage
    ↓
learningPathApi.getStudentLearningPaths(studentId)
    ↓
GET /students/{student_id}/learning-paths

Learning path details:

LearningPathPage
    ↓
learningPathApi.getLearningPath(learningPathId)
    ↓
GET /learning-paths/{learning_path_id}

The backend determines whether a path is:

PREDEFINED
PERSONALIZED
AI_GENERATED

---

6. Lesson Generation

CreateLessonPage (`/app/lessons/new`), linked from the application navigation and dashboard
    ↓
lessonApi.generateLesson()
    ↓
POST /lessons/generate

Request:

{
  "topic": "Binary Search",
  "level": 2,
  "student_input": "I understand arrays but don't understand why binary search is logarithmic.",
  "notes": "Explain using a visual example."
}

No "student_id".

The authenticated session determines the student.

The form submits once at a time and sends no `student_id`; the shared API client includes `credentials: "include"`. A successful response contains the persisted `lesson_id`, and the UI navigates to `LessonPage`, which fetches the saved lesson. From that lesson, the existing assessment and video routes remain separate actions. An explicit `AI_GENERATION_FAILED` or `VALIDATION_FAILED` response may be retried manually. A network failure, `DATABASE_ERROR`, or other server error has an uncertain persistence outcome, so the UI directs the student to Saved Lessons and does not resubmit automatically or offer an immediate retry. The API has no idempotency key; a user-initiated new request is a new generation request.

---

7. Lesson Retrieval

LessonPage
    ↓
lessonApi.getLesson(lessonId)
    ↓
GET /lessons/{lesson_id}

The response is displayed without changing authoritative lesson data.

Student lesson list:

lessonApi.getStudentLessons(studentId) → GET /students/{student_id}/lessons

For a shared structural curriculum lesson with no theory, `LessonPage` displays level selection and calls `lessonApi.personalizeCurriculumLesson(curriculumLessonId, level)` → `POST /curriculum-lessons/{curriculum_lesson_id}/personalize` with only `{"level": 1|2|3}`. The shared API client includes the `wh_session` cookie. The backend returns the owned derivative and `reused_existing`; the page navigates to its returned `lesson_id`. Level changes on a derivative use its returned `source_curriculum_lesson_id`, so the corresponding level-specific derivative is resolved. Assessment and video links use the derivative ID. The client does not supply curriculum metadata or student identity.

---

8. Progress

ProgressPage
    ↓
progressApi.getStudentProgress(studentId) → GET /students/{student_id}/progress

LessonPage
    ↓
progressApi.getLessonProgress(studentId, lessonId) → GET /students/{student_id}/lessons/{lesson_id}/progress

progressApi.updateLessonProgress(studentId, lessonId, progressData) → PUT /students/{student_id}/lessons/{lesson_id}/progress

The video page sends a playback-ended event only after the visible player reaches the end. The backend verifies a COMPLETED final-video job and derives status/percentage. Assessment completion is projected from persisted assessment attempts.

Progress statuses:

NOT_STARTED
IN_PROGRESS
COMPLETED

Progress percentage:

0–100

---

9. Video Generation

VideoPage
    ↓
videoApi.createVideoGeneration(lessonId)
    ↓
POST /lessons/{lesson_id}/video

Backend creates:

generation_job

with:

job_type = VIDEO

Before planning:

video_plan_id = null

---

10. Video Status

VideoPage
    ↓
videoApi.getVideoStatus(lessonId)

This operation calls `GET /lessons/{lesson_id}/video`. Additional video operations map as follows:

videoApi.getGenerationJob(generationJobId) → GET /generation-jobs/{generation_job_id}
videoApi.getVideoPlan(lessonId) → GET /lessons/{lesson_id}/video-plan

Frontend displays:

QUEUED
PLANNING
RENDERING_SCENE_PREVIEWS
SCENES_RENDERED
GENERATING_AUDIO
RENDERING_SCENES
GENERATING_SUBTITLES
ASSEMBLING
COMPLETED
FAILED

While a job is non-terminal, VideoPage polls `GET /generation-jobs/{generation_job_id}` sequentially. It uses only the backend's `status`, `progress_percent`, and `error_message`; polling is bounded and stops at `COMPLETED` or `FAILED`. A 404 `VIDEO_NOT_FOUND` from the lesson status route is the empty state. A 409 `ACTIVE_VIDEO_JOB_EXISTS` causes the frontend to reconnect to the existing lesson status; it does not silently submit another job.

The frontend sends an explicit `level` in the POST body only for a global curriculum lesson, whose returned `level` is null. For a student-owned lesson, the stored level is used and no level override is sent. Student identity is never included in the request.

On `COMPLETED`, the player uses the same-origin protected URL `GET /lessons/{lesson_id}/video/media`; the browser sends the `wh_session` cookie. The subtitle download uses `GET /lessons/{lesson_id}/video/subtitles`. Neither route exposes filesystem access or bypasses backend authorization.

If:

COMPLETED

the frontend displays the final MP4.

If:

FAILED

the frontend displays the backend error.

---

11. Duplicate Video Job

If the backend returns:

ACTIVE_VIDEO_JOB_EXISTS

the frontend must tell the user that video generation is already in progress.

It must not create another job automatically.

---

12. Assessment

LessonPage → AssessmentPage (`/app/lessons/:lessonId/assessment`)
    ↓
assessmentApi.createAssessment(lessonId, optionalLevel)
    ↓
POST /lessons/{lesson_id}/assessment
    ↓
assessmentApi.getAssessment(assessmentId) → GET /assessments/{assessment_id}

The frontend supplies `level` only when a global structural lesson requires an explicit curated-content level. Student lessons use their persisted level. Correct answers are never returned before submission.

AssessmentPage starts or resumes an attempt through `POST /assessments/{assessment_id}/attempts`; a repeated request returns the same active attempt.

---

13. Assessment Submission

The frontend collects:

student_answer

for each question.

It submits them through the assessment API.

assessmentApi.submitAssessment(attemptId, answers) → POST /attempts/{attempt_id}/submit
assessmentApi.getAttempt(attemptId) → GET /attempts/{attempt_id}
assessmentApi.getAssessmentHistory(studentId) → GET /students/{student_id}/assessments/history

The backend evaluates:

is_correct
score
feedback

The frontend does not calculate these values.

---

14. Assessment Lifecycle

An attempt remains `IN_PROGRESS` until valid submission. Assessment status changes from `READY` to `COMPLETED` after its first completed attempt, while repeat attempts remain allowed:

IN_PROGRESS

After successful completion:

COMPLETED

Assessment status becomes `COMPLETED` after any completed attempt, but further attempts remain available. `ResultsPage` at `/app/attempts/:attemptId` renders backend-returned scores/feedback. `AssessmentHistoryPage` at `/app/assessments/history` retrieves the authenticated student's attempts.

Assessment status:

READY
COMPLETED

Attempt status:

IN_PROGRESS
COMPLETED

---

15. Knowledge

KnowledgePage
    ↓
knowledgeApi.getStudentKnowledge(studentId) → GET /students/{student_id}/knowledge

Weak concepts, when requested:

knowledgeApi.getWeakConcepts(studentId) → GET /students/{student_id}/knowledge/weak

knowledgeApi.getStudentKnowledgeGraph(studentId) → GET /students/{student_id}/knowledge/graph

The graph uses the canonical `KnowledgeGraph` response in `DATA_CONTRACTS.md`. It includes global lessons and only this student's private lessons and knowledge. Concepts with no stored Knowledge row are displayed as `NO_EVIDENCE` with null scores; the frontend does not calculate mastery. Requests use the shared client and session cookie.

Displays:

mastery_score
confidence_score
status
attempt_count
correct_count
last_assessed_at

Statuses:

UNKNOWN
WEAK
DEVELOPING
STRONG
MASTERED

---

16. Recommendations

RecommendationsPage
    ↓
recommendationApi.getStudentRecommendations(studentId)
    ↓
GET /students/{student_id}/recommendations

Types:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

Status:

PENDING
COMPLETED

`GET` returns pending items with persisted `reason`, `priority`, and joined lesson/concept display labels. The server reconciles candidates from current persisted evidence and may create recommendation/history rows idempotently. It does not generate advice with Gemini. Completion uses the owned recommendation route and does not update progress/mastery.

Completion:

recommendationApi.completeRecommendation(recommendationId)
    ↓
POST /recommendations/{recommendation_id}/complete

---

17. Dashboard

DashboardPage
    ↓
dashboardApi.getDashboard(studentId)
    ↓
GET /students/{student_id}/dashboard

Dashboard is a backend projection of Progress, History, available curriculum paths, assessment attempts, and persisted Knowledge. It reuses existing calculations rather than rebuilding them in React. The dashboard GET can materialize justified recommendations through the same service behavior as recommendation GET; it creates no progress/mastery evidence. There is no enrollment table, so the page uses “available learning paths.”

The frontend does not reconstruct dashboard information from individual APIs unless the backend contract specifically requires it.

---

18. History

HistoryPage
    ↓
historyApi.getHistory(studentId)
    ↓
GET /students/{student_id}/history

The request uses bounded `limit`/`offset` pagination. Returned events and assessment outcomes come from `learning_history`; the frontend does not manufacture events.

History is read from backend state.

The frontend does not manufacture history events.

---

19. Standard Response Handling

Successful:

{
  "success": true,
  "data": {},
  "error": null
}

Failure:

{
  "success": false,
  "data": null,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message."
  }
}

Frontend API modules must return normalized successful data to hooks/pages and normalized errors to the UI.

---

20. HTTP Ownership

API client:
    HTTP mechanics

API modules:
    endpoint-specific requests

Hooks:
    UI state and request orchestration

Pages:
    page composition

Components:
    presentation/input

---

21. API Contract Rule

If a frontend developer believes an API needs to change:

STOP.

Do not silently modify the frontend or backend.

First update:

API_CONTRACTS.md
DATA_CONTRACTS.md
MODULES.md
FRONTEND_API_MAPPING.md

and every other affected source-of-truth document.

Then implementation may continue.

---

22. Frontend API Freeze

The frontend must consume the backend contracts exactly.

No undocumented endpoint.

No undocumented request field.

No undocumented response field used as authoritative state.

No alternate ID.

No alternate status.

No alternate error format.
