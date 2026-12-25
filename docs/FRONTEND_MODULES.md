WH — FRONTEND MODULES

1. Exact Folder Structure

frontend/
├── package.json
├── vite.config.js
├── index.html
│
└── src/
    ├── main.jsx
    ├── App.jsx
    │
    ├── api/
    │   ├── client.js
    │   ├── authApi.js
    │   ├── studentApi.js
    │   ├── courseApi.js
    │   ├── learningPathApi.js
    │   ├── lessonApi.js
    │   ├── progressApi.js
    │   ├── videoApi.js
    │   ├── assessmentApi.js
    │   ├── knowledgeApi.js
    │   ├── recommendationApi.js
    │   ├── dashboardApi.js
    │   └── historyApi.js
    │
    ├── components/
    │   ├── common/
    │   │   ├── Loading.jsx
    │   │   ├── ErrorMessage.jsx
    │   │   ├── EmptyState.jsx
    │   │   ├── Button.jsx
    │   │   ├── Modal.jsx
    │   │   └── ProgressBar.jsx
    │   │
    │   ├── auth/
    │   │   ├── LoginForm.jsx
    │   │   └── RegisterForm.jsx
    │   │
    │   ├── dashboard/
    │   │   ├── ProgressSummary.jsx
    │   │   ├── CurrentLearning.jsx
    │   │   ├── RecommendationCard.jsx
    │   │   ├── KnowledgeSummary.jsx
    │   │   └── RecentActivity.jsx
    │   │
    │   ├── course/
    │   │   ├── CourseCard.jsx
    │   │   └── CourseList.jsx
    │   │
    │   ├── learningPath/
    │   │   ├── LearningPathHeader.jsx
    │   │   ├── LearningPathList.jsx
    │   │   └── LearningPathItem.jsx
    │   │
    │   ├── lesson/
    │   │   ├── LessonHeader.jsx
    │   │   ├── LessonContent.jsx
    │   │   ├── ConceptList.jsx
    │   │   ├── ExampleList.jsx
    │   │   └── LessonProgress.jsx
    │   │
    │   ├── video/
    │   │   ├── VideoStatus.jsx
    │   │   ├── VideoPlayer.jsx
    │   │   └── VideoControls.jsx
    │   │
    │   ├── assessment/
    │   │   ├── AssessmentHeader.jsx
    │   │   ├── QuestionCard.jsx
    │   │   ├── AnswerInput.jsx
    │   │   └── AssessmentProgress.jsx
    │   │
    │   ├── results/
    │   │   ├── ScoreSummary.jsx
    │   │   ├── QuestionResult.jsx
    │   │   └── FeedbackList.jsx
    │   │
    │   ├── knowledge/
    │   │   ├── KnowledgeCard.jsx
    │   │   ├── KnowledgeList.jsx
    │   │   └── MasteryStatus.jsx
    │   │
    │   ├── recommendation/
    │   │   ├── RecommendationList.jsx
    │   │   └── RecommendationItem.jsx
    │   │
    │   └── history/
    │       ├── HistoryList.jsx
    │       └── HistoryItem.jsx
    │
    ├── pages/
    │   ├── LoginPage.jsx
    │   ├── RegisterPage.jsx
    │   ├── DashboardPage.jsx
    │   ├── CoursesPage.jsx
    │   ├── CourseDetailPage.jsx
    │   ├── LearningPathPage.jsx
    │   ├── LessonPage.jsx
    │   ├── CreateLessonPage.jsx
    │   ├── VideoPage.jsx
    │   ├── AssessmentPage.jsx
    │   ├── ResultsPage.jsx
    │   ├── AssessmentHistoryPage.jsx
    │   ├── KnowledgePage.jsx
    │   ├── ProgressPage.jsx
    │   ├── RecommendationsPage.jsx
    │   └── HistoryPage.jsx
    │
    ├── layouts/
    │   ├── AuthLayout.jsx
    │   └── AppLayout.jsx
    │
    ├── hooks/
    │   ├── useAuth.js
    │   ├── useDashboard.js
    │   ├── useLesson.js
    │   ├── useVideo.js
    │   ├── useAssessment.js
    │   ├── useKnowledge.js
    │   └── useRecommendations.js
    │
    ├── context/
    │   └── AuthContext.jsx
    │
    ├── routes/
    │   ├── ProtectedRoute.jsx
    │   └── AppRoutes.jsx
    │
    ├── utils/
    │   ├── errors.js
    │   ├── formatters.js
    │   └── constants.js
    │
    └── styles/
        ├── global.css
        ├── auth.css
        ├── dashboard.css
        ├── lesson-generation.css
        ├── course.css
        ├── learningPath.css
        ├── lesson.css
        ├── video.css
        ├── assessment.css
        ├── knowledge.css
        ├── recommendation.css
        └── history.css

---

2. API Client

"src/api/client.js"

Responsibilities:

- base API URL
- HTTP requests
- "credentials: "include""
- JSON parsing
- standard response handling
- error conversion

The client must understand the backend standard:

{
  "success": true,
  "data": {},
  "error": null
}

or:

{
  "success": false,
  "data": null,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message."
  }
}

---

3. API Modules

Each API module contains only HTTP communication.

authApi.js

register()
login()
logout()
getCurrentStudent()

`getCurrentStudent()` calls `GET /students/me` and is used to rehydrate temporary authentication state when the frontend starts. It sends no student ID.

studentApi.js

getStudent(studentId)

courseApi.js

getCourses()
getCourse(courseId)

learningPathApi.js

getStudentLearningPaths(studentId)
getLearningPath(learningPathId)

lessonApi.js

generateLesson(data)
getLesson(lessonId)
personalizeCurriculumLesson(curriculumLessonId, level)
getStudentLessons(studentId)

progressApi.js

getStudentProgress(studentId)
getLessonProgress(studentId, lessonId)
updateLessonProgress(studentId, lessonId, progressData)

videoApi.js

createVideoGeneration(lessonId)
getVideoStatus(lessonId)
getGenerationJob(generationJobId)
getVideoPlan(lessonId)
getVideoMediaUrl(lessonId)
getSubtitlesUrl(lessonId)

The media URL helpers produce URLs for the protected backend routes; they do not fetch media or expose filesystem paths. The browser sends the same-origin `wh_session` cookie for media playback and SRT download.

assessmentApi.js

createAssessment(lessonId, optionalLevel)
getAssessment(assessmentId)
startAssessment(assessmentId)
submitAssessment(attemptId, answers)
getAttempt(attemptId)
getAssessmentHistory(studentId)

All assessment requests use the shared API client and `credentials: "include"`. The frontend does not calculate scores or correctness.

knowledgeApi.js

getStudentKnowledge(studentId)
getWeakConcepts(studentId)
getStudentKnowledgeGraph(studentId)

recommendationApi.js

getStudentRecommendations(studentId)
completeRecommendation(recommendationId)

dashboardApi.js

getDashboard(studentId)

historyApi.js

getHistory(studentId)

getHistory accepts bounded `limit` and `offset` pagination options.

The exact HTTP paths and methods are those frozen in "API_CONTRACTS.md". Frontend code must not invent alternate endpoints.

---

4. Pages

LoginPage

Responsibilities:

- collect email
- collect password
- call login API
- display errors
- navigate to dashboard after success

RegisterPage

Responsibilities:

- collect name
- collect email
- collect password
- call registration API
- display errors
- navigate to login after successful registration

DashboardPage

Loads dashboard data and displays the student's current learning state.

Uses `useDashboard` for the aggregate endpoint and saved-lesson library. It shows the existing overall Progress Service summary, required-item course/path summaries, recent persisted activity, stored Knowledge counts, and evidence-based recommendations. Loading, empty, retry, and section-empty states are visible. It does not calculate completion or infer enrollment.

CoursesPage

Displays available courses.

CourseDetailPage

Displays selected course and applicable learning paths.

LearningPathPage

Displays ordered lessons.

LessonPage

Loads and displays existing lesson content. When a shared structural curriculum lesson has no theory, it offers levels 1–3 and requests a private derivative through `personalizeCurriculumLesson`; it navigates to the returned persisted lesson and keeps assessment/video actions on that derivative. Changing level resolves through the derivative's source curriculum ID. It retains the loaded source page and selector after a personalization failure so the student can retry.

CreateLessonPage

Routed at `/app/lessons/new`, it collects the documented topic, level, student input, and notes, submits through `lessonApi.generateLesson`, disables repeat submission while a request is active, and opens the returned persisted lesson. Explicit provider/content failures permit a deliberate retry. Network, persistence, and other ambiguous server failures direct the student to check Saved Lessons and block immediate resubmission because the API has no idempotency contract.

VideoPage

Displays video generation state or final video.

AssessmentPage

Prepares/retrieves the lesson assessment, requests an explicit global lesson level when needed, resumes or starts an attempt, collects answers, and submits once.

ResultsPage

Displays completed results returned by the backend, with per-question feedback and retry/history navigation.

AssessmentHistoryPage

Displays the authenticated student's assessment attempts, with loading, empty, and error states.

KnowledgePage

Loads and displays the authenticated student's persisted lesson/concept graph and per-concept evidence state. It has loading, empty, error/retry, and refresh states. The page links concepts to accessible lessons and refreshes from the backend whenever opened after an assessment result; it does not calculate mastery.

RecommendationsPage

Loads the authenticated student's pending recommendation list, displays its server-provided explanation/priority and real lesson/concept destinations, and calls the existing completion API. It handles loading, empty, API error/retry, and completion failure states. It does not create candidate logic.

HistoryPage

Displays paginated persisted learning events and stored assessment outcomes with loading, empty, error, refresh, and page-navigation states.

ProgressPage

Displays backend-calculated lesson and assessment progress totals. It does not calculate completion or mastery.

LessonProgress

Displays one accessible lesson's persisted-evidence projection. The video player records playback-ended progress through the existing progress API; it cannot mark a failed/incomplete video complete.

---

5. Hooks

Hooks contain page-level frontend state and API orchestration.

They must not contain backend business rules.

`LessonPage` currently loads lessons directly through `lessonApi.getLesson`. `useLesson.js` is not imported by the routed lesson flow and is not the generation entry point. `CreateLessonPage` owns the generation form and calls the existing `lessonApi.generateLesson`; it does not generate content itself.

---

6. AuthContext

"AuthContext.jsx" stores temporary frontend authentication state.

At startup it calls `authApi.getCurrentStudent()` to restore the current student's UI state from `GET /students/me`. A 401 response leaves the frontend unauthenticated; identity remains backend-controlled by `wh_session`.

It may store:

currentStudent
isAuthenticated
isLoading

It must not store the session secret.

The actual session remains in the browser cookie managed by the backend/browser.

---

7. ProtectedRoute

Checks frontend authentication state.

If authentication is unavailable:

→ /login

The backend still performs authoritative authentication on every protected API request.

---

8. Video Polling

Video generation uses polling in V1.

After creating a video-generation job:

GET video status
       ↓
wait
       ↓
GET video status
       ↓
wait
       ↓
...

The lesson status route is used to reconnect after page reload or an active-job conflict. While non-terminal, the frontend polls the existing job-ID status route one request at a time, using a bounded timer. It stops at `COMPLETED` or `FAILED`; there is no cancellation endpoint. The player and SRT download use the protected lesson media/subtitle routes only after completion.

Polling stops when:

COMPLETED

or:

FAILED

Frontend must not invent additional job states.

The backend states are:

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

---

9. Component Rule

Reusable components must not contain page-specific business logic.

For example:

VideoPlayer

only displays a video.

It does not generate the video.

QuestionCard

only displays a question and collects an answer.

It does not evaluate the answer.

---

10. Frontend Error Handling

The frontend displays the backend's human-readable error message.

The frontend may provide friendly UI around it.

The frontend must preserve important backend error codes.

Example:

ACTIVE_VIDEO_JOB_EXISTS

must not be silently converted into a generic failure.

---

11. Frontend State Ownership

Backend:
    authentication
    student identity
    database state
    lesson state
    video state
    assessment state
    knowledge state
    recommendation state
    progress state

Frontend:
    current page
    form inputs
    loading state
    temporary selected answers
    modal visibility
    temporary UI state

---

12. Module Dependency Direction

Pages
 ↓
Hooks
 ↓
API modules
 ↓
API client
 ↓
FastAPI

Components are used by Pages/Hooks as appropriate.

API modules must not import React components.

Components must not directly access backend implementation.

---

13. Forbidden Frontend Architecture

Do not create:

frontend → Gemini
frontend → SQLite
frontend → Manim
frontend → FFmpeg
frontend → filesystem
frontend → SQLAlchemy

All must go through FastAPI.

---

14. Frontend Module Freeze

The folder names, module names, page names, component names, and responsibilities in this document are frozen for V1.
