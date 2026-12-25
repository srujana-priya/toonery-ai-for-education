WH — FRONTEND ARCHITECTURE

1. Purpose

This document defines the complete V1 frontend architecture for WH.

The frontend provides the user interface for:

- authentication
- dashboard
- courses
- learning paths
- lessons
- video generation and playback
- assessments
- assessment results
- knowledge
- recommendations
- learning history
- progress tracking

The frontend does not implement educational intelligence, database logic, video generation, assessment evaluation, mastery calculation, or recommendation logic.

Those responsibilities belong to the FastAPI backend.

---

2. V1 Technology

Frontend stack

- React
- JavaScript
- JSX
- React Router
- Fetch API
- CSS
- Vite

No TypeScript in V1.

No Redux in V1.

No unnecessary state-management framework.

No direct database access.

No direct Gemini API access.

No direct Manim execution.

No direct FFmpeg execution.

No direct filesystem access.

---

3. Frontend Responsibility

The frontend is responsible for:

1. displaying application state
2. collecting user input
3. sending HTTP requests to FastAPI
4. displaying successful responses
5. displaying loading states
6. displaying errors
7. maintaining temporary UI state
8. navigating between pages
9. polling video-generation status
10. displaying lesson content
11. displaying video
12. collecting assessment answers
13. displaying assessment results
14. displaying dashboard data
15. displaying knowledge and recommendations

The frontend must not calculate authoritative:

- mastery
- assessment scores
- recommendation priority
- prerequisite relationships
- lesson completion
- video-generation status
- knowledge status

The backend is authoritative for all of these.

---

4. System Boundary

USER
 ↓
REACT FRONTEND
 ↓ HTTP
FASTAPI API
 ↓
SERVICES
 ↓
DATABASE / GEMINI / VIDEO ENGINE

The frontend never bypasses FastAPI.

---

5. Authentication

V1 uses the backend's signed session cookie:

wh_session

The frontend does not create JWTs.

The frontend does not store authentication tokens in localStorage.

The frontend does not implement password hashing.

Login:

React
 ↓
POST /auth/login
 ↓
FastAPI
 ↓
signed wh_session cookie

After login, authenticated requests use the browser's session cookie.

Fetch requests that require the session must use:

credentials: "include"

When the frontend starts, it calls `GET /students/me` through `authApi.getCurrentStudent()` to rehydrate temporary UI authentication state. The backend identifies the student from `wh_session`; the frontend does not supply a student ID for this operation.

Logout:

POST /auth/logout

The frontend then clears its temporary authentication/UI state and navigates to "/login".

---

6. Frontend Routes

The canonical React routes are:

/login
/register

/app
/app/dashboard
/app/courses
/app/courses/:courseId
/app/learning-paths/:learningPathId
/app/lessons/:lessonId
/app/lessons/:lessonId/video
/app/assessments/:assessmentId
/app/assessments/:assessmentId/results
/app/knowledge
/app/recommendations
/app/history

Authenticated application pages are under "/app".

The implemented Knowledge page route is `/app/knowledge`. It requests the authenticated student's graph from `GET /students/{student_id}/knowledge/graph`; it does not calculate mastery or construct graph relationships. Navigation from a concept to a related lesson uses the existing lesson route. Global lesson nodes keep a null level and require explicit level selection when starting an assessment.

Authentication pages are outside "/app".

---

7. Route Protection

Unauthenticated users attempting to access "/app/*" are redirected to:

/login

Authenticated users attempting to access "/login" or "/register" may be redirected to:

/app/dashboard

The backend remains the authoritative authentication and ownership authority.

Frontend route protection is only a user-experience mechanism.

---

8. Main User Flow

REGISTER
   ↓
LOGIN
   ↓
DASHBOARD
   ↓
COURSES
   ↓
LEARNING PATH
   ↓
LESSON
   ↓
GENERATE / VIEW VIDEO
   ↓
WATCH LESSON
   ↓
ASSESSMENT
   ↓
SUBMIT
   ↓
RESULTS
   ↓
KNOWLEDGE / RECOMMENDATIONS
   ↓
DASHBOARD

---

9. Dashboard

Dashboard displays backend-provided:

- overall progress
- current course
- current learning path
- recommended next lesson
- course progress
- strong concepts
- developing concepts
- weak concepts
- recent lessons
- assessment scores
- improvement
- knowledge overview
- recommendations
- learning history summary

The frontend does not invent dashboard calculations.

---

10. Course Page

Displays:

- course title
- description
- difficulty
- learning paths applicable to the student
- lesson/path information returned by backend

The frontend does not generate course structure.

---

11. Learning Path Page

Displays:

- learning path title
- description
- path type
- ordered lessons
- required/non-required status
- lesson progress

Lesson order comes from:

learning_path_items.sequence_number

The frontend does not reorder lessons.

---

12. Lesson Page

Displays:

- lesson title
- topic
- level
- objective
- explanation
- concepts
- examples
- important points
- prerequisites
- visual requirements
- assessment information
- lesson progress
- video availability

The lesson JSON returned by the backend is authoritative.

---

13. Lesson Generation

The frontend sends:

{
  "topic": "Binary Search",
  "level": 2,
  "student_input": "I understand arrays but don't understand why binary search is logarithmic.",
  "notes": "Explain using a visual example."
}

The frontend does NOT send:

student_id

The backend obtains student identity from the authenticated session.

---

14. Video Page

The video page displays:

- video generation state
- backend-reported generation progress when supplied
- final video
- playback controls
- a downloadable synchronized SRT when available
- lesson information

Video generation is asynchronous.

The frontend must not assume that video generation is instantaneous.
The page starts work through `POST /lessons/{lesson_id}/video`, reconnects to the latest lesson job after reload using `GET /lessons/{lesson_id}/video` and polls `GET /generation-jobs/{generation_job_id}` sequentially. Polling has a finite attempt limit and stops on `COMPLETED` or `FAILED`; no cancel API exists. Playback and subtitle download use authenticated same-origin backend routes and are shown only after `COMPLETED`.

---

15. Assessment Page

The assessment page displays:

- title
- instructions
- questions
- options where applicable
- answer input
- submit button
- question progress

Correct answers are never displayed before submission.

The frontend sends student answers to the backend.

The backend evaluates them.

---

16. Results Page

Displays:

- score
- percentage
- question results
- feedback
- concept-related performance
- completion state
- recommendations where provided

The frontend does not calculate the authoritative score.

---

17. Knowledge Page

Displays backend-provided:

- concepts
- mastery scores
- confidence
- status
- attempt count
- correct count
- last assessed information

Mastery statuses:

UNKNOWN
WEAK
DEVELOPING
STRONG
MASTERED

---

18. Recommendation Page

Displays:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

with:

- reason
- priority
- status
- associated concept/lesson

The frontend does not decide what the student should learn next.

---

19. History Page

Displays learning-history events returned by the backend.

The frontend does not create authoritative history events.

---

20. UI State Principles

Every API-driven page must support:

LOADING
SUCCESS
EMPTY
ERROR

Operations that modify state must additionally support:

SUBMITTING
SUCCESS
ERROR

Video generation must support:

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

These values must exactly match backend contracts.
Progress is displayed only when present in the job-status response; the frontend does not synthesize stage percentages or a successful state.

---

21. Frontend Architecture Rule

Components display state.

Hooks manage frontend interaction/state.

API modules communicate with FastAPI.

Pages compose components.

No component directly constructs business logic.

No component directly calls Gemini.

No component directly accesses SQLite.

No component directly executes Manim.

No component directly executes FFmpeg.

---

22. V1 Non-Goals

The frontend will not implement:

- real-time WebSockets
- Redux
- offline mode
- mobile native application
- cloud storage
- collaborative learning
- administrator dashboard
- teacher dashboard
- payment system
- social features
- chat system
- JWT
- client-side AI
- client-side knowledge graph calculations

---

23. Final Frontend Architecture

React
│
├── Pages
│
├── Components
│
├── Layout
│
├── Hooks
│
├── API
│
├── Context
│
├── Utils
│
└── Styles
        │
        ↓
     FastAPI
        │
        ↓
    WH Backend

This architecture is frozen for V1.
