WH — FRONTEND UI CONTRACTS

1. Purpose

This document freezes the user-interface behavior of WH V1.

---

2. Global UI States

Every data-loading page supports:

LOADING
SUCCESS
EMPTY
ERROR

ProgressPage and HistoryPage support these same states. History pages use server-provided totals and pagination; progress numbers are displayed from the backend without local recomputation.

Every mutation supports:

IDLE
SUBMITTING
SUCCESS
ERROR

Buttons must be disabled while the same operation is being submitted when duplicate submission could create duplicate backend operations.

---

3. Login

Inputs:

email
password

Actions:

Login
Register

Success:

→ /app/dashboard

Failure:

display backend error

---

4. Register

Inputs:

name
email
password

Success:

→ /login

Failure:

display backend error

---

5. Dashboard

The dashboard is the main student home page.

It contains:

Progress Summary
Current Learning
Recommended Next Lesson
Knowledge Summary
Recent Activity

The page must remain useful even if one optional dashboard section has no data.

The dashboard calls the aggregate endpoint and shows backend-calculated overall progress, available curriculum path progress, recent persisted activity, stored knowledge counts, and current recommendations. Since V1 has no enrollment table, shared active curriculum and owned paths are “available” rather than “enrolled.” Empty optional sections remain visible as helpful empty states. It provides retry for a failed load and does not show fabricated counts.

---

6. Courses

Course card contains:

title
description
difficulty

Selecting a course opens:

/app/courses/:courseId

---

7. Learning Path

Displays:

path title
description
path type
lesson sequence
lesson status

Each lesson can open its lesson page.

An empty structural curriculum lesson is not displayed as an empty theory page: show a level selector for Beginner (1), Technical (2), or Advanced (3), a submit/loading state, and a safe retryable error. Submission requests a private derivative; on success the page navigates to the returned saved lesson. Existing derivative content is shown directly, with a level-change control that resolves through its source curriculum ID. The shared source record is never edited. Keep progress, assessment, and video actions attached to the private derivative ID. Do not create progress just from opening a lesson.

---

8. Lesson

The lesson page is divided into:

Lesson Header
Objective
Explanation
Concepts
Examples
Important Points
Prerequisites
Video
Assessment
Progress

The page must not expose raw internal database fields unnecessarily.

---

9. Lesson Generation UI

The generation form contains:

Topic
Level
Student Input
Notes

Level selection:

1 — Beginner
2 — College / Technical
3 — Advanced / Deep

While generating:

loading state

On success:

navigate to the returned persisted lesson; the existing Lesson page displays its server-fetched content

On failure:

display the sanitized backend error. Permit manual retry after explicit `AI_GENERATION_FAILED` or `VALIDATION_FAILED` responses. For a network, persistence, or other server error with uncertain commit outcome, do not immediately resubmit; direct the student to the dashboard's Saved Lessons list to check whether the request succeeded. The current API does not define an idempotency key.

The routed form is `/app/lessons/new`, linked from the dashboard and application navigation. On success, navigate to the returned persisted lesson. The existing lesson page then offers assessment and video actions; lesson generation itself does not create a video job.

---

10. Video UI

Before generation:

Generate Video

For a global curriculum lesson whose returned `level` is null, the student selects level 1, 2, or 3 before submitting. A student-owned lesson uses its stored level and sends no override. The request never supplies `student_id`.

After job creation:

Video generation started

During generation:

Current status
Backend-reported progress percentage when supplied

The page polls the existing job-status API sequentially with a finite limit. It stops at `COMPLETED` or `FAILED`; no cancellation endpoint is available. A duplicate-active response reconnects to the existing lesson job rather than creating another job.

Completed:

Video Player
Download synchronized subtitles (.srt)

Playback and subtitle links use the protected backend media routes. They are not shown before `COMPLETED`.

Failed:

Generation failed
Retry

The UI must never pretend that a video exists before backend status is "COMPLETED".

---

11. Video Player

The video player displays the final MP4 returned by the backend.

The frontend does not manipulate the generated video.

The backend-generated video is authoritative.

---

12. Assessment UI

V1 assessment contains exactly:

5 questions

Supported types:

MCQ
FILL_BLANK
SHORT_ANSWER
CODE_OUTPUT

The UI renders the appropriate answer input based on "question_type".

The lesson page links to the assessment route. For a global lesson, AssessmentPage requires an explicit level before preparation; it never guesses from the topic. Student-owned lessons use their stored level. Preparation, attempt start, and submission have disabled/loading states and display backend errors. Reopening an active assessment resumes its server attempt ID. All five answers must be supplied before submission is enabled.

---

13. Assessment Submission

Before submission:

Submit Assessment

During submission:

Submitting...

After success:

→ Results

The user cannot accidentally submit the same attempt repeatedly through rapid button presses.

---

14. Results

Results display:

score
percentage
question results
feedback

Where available:

concept performance
recommendations

The assessment/results UI displays backend-provided scores, correctness, correct answers, explanations, and feedback. A completed attempt updates persisted concept mastery atomically on the backend; ResultsPage links to the Knowledge page, which fetches fresh graph data when opened. Recommendations are loaded and completed through their separate authenticated API; completing one is not assessment or mastery evidence.

Assessment history is available at `/app/assessments/history`. It supports loading, empty and error states, links to completed result details, and an in-progress status.

The frontend does not calculate the final score.

---

15. Knowledge

Knowledge cards display:

Concept
Mastery
Confidence
Status
Attempts
Correct
Last Assessed

When no Knowledge row exists, show `No assessment evidence yet`; do not render a fabricated zero-percent mastery value. A persisted `UNKNOWN` row is actual evidence with a low mastery estimate and must be visually distinct from `NO_EVIDENCE`. Global structural lesson nodes have no stored level and explain that an explicit level is selected when starting an assessment. The page provides loading, empty, error/retry, and manual refresh states and links only to lessons returned by the backend graph.

Status presentation:

UNKNOWN
WEAK
DEVELOPING
STRONG
MASTERED

---

16. Recommendations

Each recommendation displays:

type
reason
priority
status

If the recommendation is associated with a lesson, the user can navigate to that lesson.

If the recommendation is associated with a concept, the UI can display the concept information and link to the Knowledge page.

Completion is performed through the backend. The UI may update the item from the returned status for the current view; it does not treat completion as lesson or mastery evidence. A future refresh reflects the server's pending list.

---

17. History

History displays events chronologically.

Supported event types:

LESSON_CREATED
LESSON_COMPLETED
VIDEO_STARTED
VIDEO_COMPLETED
ASSESSMENT_STARTED
ASSESSMENT_ATTEMPT_COMPLETED
KNOWLEDGE_UPDATED
RECOMMENDATION_CREATED
RECOMMENDATION_COMPLETED

---

18. Empty States

Examples:

No courses available.
No recommendations yet.
No assessment history yet.
No knowledge data yet.
No learning history yet.

Empty state must not be treated as an error.

---

19. Error States

Errors must be understandable to the student.

The frontend may transform presentation wording, but must preserve the backend error meaning.

No silent failure.

No fake success.

No fabricated data.

---

20. Loading States

Every long-running operation must provide visible feedback.

Examples:

Loading lesson...
Generating lesson...
Creating video...
Generating audio...
Rendering video...
Preparing assessment...
Loading knowledge...

The frontend must use actual backend state where available.

---

21. Navigation

Primary navigation:

Dashboard
Courses
Knowledge
Recommendations
History

Lesson-specific navigation may expose:

Lesson
Video
Assessment
Results

Logout is available from the application layout.

---

22. Responsive Requirement

V1 must work on:

desktop
laptop
tablet
mobile browser

The UI must not depend on a specific screen resolution.

---

23. Accessibility Baseline

Interactive elements must have:

- readable labels
- keyboard-accessible controls
- visible focus states
- meaningful button text
- form labels
- useful error messages

---

24. Visual Design Direction

V1 UI should be:

- clean
- educational
- readable
- modern
- simple
- responsive

Avoid excessive animation.

The learning content is the visual focus.

The frontend should not visually compete with the generated educational videos.

---

25. Frontend Data Rule

Backend data is authoritative.

Frontend temporary state is disposable.

Refreshing the page must retrieve authoritative state from the backend.

The frontend must not depend on previous React state to reconstruct database state.

---

26. Final UI Contract

The frontend is a presentation and interaction layer.

It does not become a second backend.

It does not duplicate WH intelligence.

It does not duplicate knowledge calculations.

It does not duplicate assessment evaluation.

It does not duplicate video generation.

It displays and controls the user interaction with the frozen WH backend.

This UI contract is frozen for V1.
