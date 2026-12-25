WH — API_CONTRACTS.md

1. Purpose

This document defines the HTTP API exposed by the WH FastAPI backend.

The API is the boundary between:

React Frontend
      ↓
FastAPI API
      ↓
Services
      ↓
Database / AI / Video / Assessment / Knowledge

The API must remain consistent with:

- "ARCHITECTURE.md"
- "DATABASE_SCHEMA.md"
- "KNOWLEDGE_GRAPH.md"
- "DATA_CONTRACTS.md"
- "MODULES.md"
- "AI_CODE_GENERATION_RULES.md"

---

2. Base URL

V1 local backend:

http://127.0.0.1:8000

V1 routes have no version prefix. Every path in this contract is rooted directly at `/`; `/api/v1` is not part of the current architecture and no compatibility aliases are provided.

---

3. Standard Response

Every API endpoint uses the standard response envelope.

Success:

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

---

4. Authentication

V1 uses local signed session authentication.

JWT is NOT used.

The session is implemented using:

Starlette SessionMiddleware

Cookie:

wh_session

The authenticated "student_id" is obtained from the active session.

The client must never be trusted to determine the authenticated student.

Student-owned routes must verify that the requested resource belongs to the authenticated student.

---

5. Authentication Routes

POST "/auth/register"

Creates a student account.

Request

{
  "name": "Student Name",
  "email": "student@example.com",
  "password": "password"
}

Response

{
  "success": true,
  "data": {
    "student_id": "STU_000001",
    "name": "Student Name",
    "email": "student@example.com",
    "created_at": "2026-10-06T10:00:00Z"
  },
  "error": null
}

Password is never returned.

Errors

EMAIL_ALREADY_EXISTS
INVALID_INPUT

---

POST "/auth/login"

Authenticates a student and creates the active session.

Request

{
  "email": "student@example.com",
  "password": "password"
}

Response

{
  "success": true,
  "data": {
    "student_id": "STU_000001",
    "name": "Student Name",
    "email": "student@example.com"
  },
  "error": null
}

The response does not expose the session secret or cookie contents.

---

POST "/auth/logout"

Ends the current session.

Response

{
  "success": true,
  "data": {
    "message": "Logged out successfully."
  },
  "error": null
}

---

6. Student Routes

GET "/students/me"

Returns the currently authenticated student's safe profile for frontend session rehydration.

Authentication is required. The student identity comes only from `wh_session`; this operation accepts no `student_id` in the path, query, or request body.

Response:

{
  "success": true,
  "data": {
    "student_id": "STU_000001",
    "name": "Student Name",
    "email": "student@example.com",
    "created_at": "2026-10-06T10:00:00Z"
  },
  "error": null
}

`password_hash` and password are never returned. Unauthenticated requests return `401 UNAUTHORIZED`.

GET "/students/{student_id}"

Returns the authenticated student's profile.

The "{student_id}" must match the authenticated session.

Response

{
  "success": true,
  "data": {
    "student_id": "STU_000001",
    "name": "Student Name",
    "email": "student@example.com",
    "created_at": "...",
    "last_login_at": "..."
  },
  "error": null
}

A student cannot retrieve another student's private profile.

---

7. Course Routes

GET "/courses"

Returns active courses.

Response

{
  "success": true,
  "data": {
    "courses": []
  },
  "error": null
}

Only courses with:

is_active = true

are returned.

---

GET "/courses/{course_id}"

Returns one active course and its available learning-path information.

The response identifies:

- course information,
- applicable predefined learning paths,
- student-specific learning paths where applicable.

---

8. Learning Path Routes

GET "/students/{student_id}/learning-paths"

Returns learning paths applicable to the authenticated student.

This includes:

1. predefined paths belonging to active courses,
2. student-specific personalized paths belonging to the authenticated student.

The requested "{student_id}" must match the authenticated session.

---

GET "/learning-paths/{learning_path_id}"

Returns:

learning path
    ↓
ordered learning_path_items
    ↓
lessons

Items must be returned in ascending:

sequence_number

Access is allowed only when the path is:

- a publicly applicable predefined path, or
- owned by the authenticated student.

---

9. Lesson Routes

POST "/lessons/generate"

Creates a lesson using the AI Teaching Engine.

Request

The client does NOT provide "student_id".

{
  "topic": "Binary Search",
  "level": 2,
  "student_input": "I understand arrays but don't understand why binary search is logarithmic.",
  "notes": "Explain using a visual example."
}

The backend obtains:

student_id

from the authenticated session.

Response

{
  "success": true,
  "data": {
    "lesson_id": "LES_000001",
    "student_id": "STU_000001",
    "topic": "Binary Search",
    "level": 2,
    "title": "Understanding Binary Search",
    "objective": "...",
    "status": "GENERATED"
  },
  "error": null
}

The endpoint does not return unvalidated provider output.

Groq output, or eligible Gemini fallback output, is validated against the same lesson contract before the lesson is persisted and returned. Provider choice and fallback metadata are not exposed in this response. Lesson provider routing does not change the request, response envelope, authentication, or persistence contract.

Possible errors

UNAUTHORIZED
INVALID_INPUT
AI_GENERATION_FAILED
VALIDATION_FAILED
DATABASE_ERROR

---

POST `/curriculum-lessons/{curriculum_lesson_id}/personalize`

Creates or reuses a private level-specific lesson from an existing shared structural curriculum lesson. Authentication is required; the student ID is taken only from `wh_session`. The request body accepts exactly:

```json
{"level": 1}
```

`level` must be the integer `1`, `2`, or `3`. Client-supplied `student_id`, topic, title, or curriculum metadata is rejected. The backend verifies that the path lesson is a shared structural item in a predefined curriculum path, then uses its stored topic/title. Exact validated curated content is preferred; if that source has no entry for the requested level, the existing lesson-generation service is used and its normal schema/semantic validation applies.

Success uses the standard envelope and returns the serialized student-owned lesson:

```json
{
  "success": true,
  "data": {
    "source_curriculum_lesson_id": "LES_000001",
    "reused_existing": false,
    "lesson": {"lesson_id": "LES_000065", "student_id": "STU_000001", "source_curriculum_lesson_id": "LES_000001", "level": 1}
  },
  "error": null
}
```

The example lesson object is abbreviated; its complete fields use the existing lesson response shape with the additive nullable `source_curriculum_lesson_id`. A same-owner/source/level valid derivative is returned with `reused_existing: true`; different levels/students are separate. Existing corrupt matching content returns an explicit error and is not replaced. The database uniqueness constraint and write transaction make concurrent creation safe. Errors include `UNAUTHORIZED`, `INVALID_INPUT`, `CURRICULUM_LESSON_NOT_FOUND`, `CURRICULUM_CONTENT_UNAVAILABLE`, `VALIDATION_FAILED`, `AI_GENERATION_FAILED`, and `DATABASE_ERROR` as applicable. This operation creates no assessment, progress row, or video job.

---

GET "/lessons/{lesson_id}"

Returns the complete lesson. Authentication is required. A global curriculum lesson (`student_id = null`) is readable by any authenticated student. A student-owned lesson (`student_id` is non-NULL) is readable only by the matching authenticated student.

The lesson representation includes nullable `source_curriculum_lesson_id`. It is NULL for existing global curriculum lessons and ad-hoc student lessons, and identifies the shared source only for a validated private curriculum derivative. This additive field does not change the behavior of the route or infer provenance for legacy rows.

---

GET "/students/{student_id}/lessons"

Returns student-owned lessons belonging to the authenticated student. Global curriculum lessons are retrieved through their learning path and are not presented as student-owned lessons.

The "{student_id}" must match the authenticated session.

V1 does not define undocumented query parameters.

---

10. Progress Routes

GET "/students/{student_id}/lessons/{lesson_id}/progress"

Returns lesson progress.

Response

{
  "success": true,
  "data": {
    "lesson_progress_id": "PRG_000001",
    "student_id": "STU_000001",
    "lesson_id": "LES_000001",
    "status": "COMPLETED",
    "video_watched": false,
    "video_completed": false,
    "assessment_completed": true,
    "progress_percent": 100.0
  },
  "error": null
}

When no progress row or learning activity exists, the same shape is returned with `lesson_progress_id`, `started_at`, and `completed_at` set to null and all activity flags false. This is a read-only projection; GET does not create a row.

Allowed progress statuses:

NOT_STARTED
IN_PROGRESS
COMPLETED

---

PUT "/students/{student_id}/lessons/{lesson_id}/progress"

Updates lesson progress.

Request

{
  "video_watched": true,
  "video_completed": true,
  "assessment_completed": false,
  "progress_percent": 50.0
}

The backend validates:

0.0 <= progress_percent <= 100.0

The backend determines the appropriate progress status.

The client cannot directly set an invalid status.

The request must include the four fields above. The service verifies claimed video completion against a COMPLETED video job for the same student and lesson, and verifies assessment completion against a persisted COMPLETED assessment attempt. A rejected/in-progress job or attempt cannot create completion. Progress status and percentage are computed by the backend; the submitted percentage is range-validated but is not authoritative. A video watched event is accepted only for a lesson with a completed final-video job and is persisted idempotently.

`GET /students/{student_id}/progress` returns aggregate progress for all global curriculum lessons plus lessons owned by that student:

```json
{"success":true,"data":{"student_id":"STU_000001","completed_lessons":1,"available_lessons":64,"completion_percent":1.6,"completed_assessments":1,"available_assessments":2,"assessment_completion_percent":50.0,"completed_attempts":1,"in_progress_attempts":0,"completed_videos":1},"error":null}
```

The aggregate counts a lesson complete only after a persisted completed assessment attempt for that student and lesson. It counts each lesson once even when the student has multiple attempts. Assessment totals include assessments actually prepared for the student; completion counts distinct assessments with a completed attempt. Video totals count only COMPLETED generation jobs, which are gated by final-video validation. No totals are fabricated for lessons or assessments that do not exist.

---

11. Video Routes

POST "/lessons/{lesson_id}/video"

Creates a video generation job.

This is the end-to-end video-generation contract. Phase 5 does not add a standalone public planning endpoint or expose a planning-only job state; internal planning may persist a validated plan while the rendering pipeline is developed.

The route validates and authorizes the request, creates and commits a `QUEUED` job, then registers `run_video_generation_job(generation_job_id)` with FastAPI `BackgroundTasks`. The response is `201 Created` with the creation-time `QUEUED` snapshot; the worker receives only the committed job ID and owns its database sessions. One worker invocation normally advances through committed checkpoints in a bounded loop to `COMPLETED` or `FAILED`. It may instead exit safely without changing status if it cannot establish ownership, read the current database status, or confirm that a checkpoint changed. A readable active job that makes no progress while owned is recorded as `FAILED` with the existing safe code. It does not automatically retry a handled failed stage. A per-job thread/file lock serializes concurrent invocations. For a stale `PLANNING` job with no persisted plan, successful acquisition of the exclusive per-job OS lock proves that no cooperating worker remains live; the job is atomically returned to `QUEUED` and planning may be recovered once. `GenerationJob.planning_recovery_count` is the durable limit and is incremented in that same transition; missing owner-sidecar metadata cannot reset it, while corrupt metadata blocks recovery. A duplicate POST for any active job keeps the same 409 response envelope and may re-dispatch its job ID; a live owner makes the duplicate a bounded no-op. Windows lock contention waits at most three seconds before returning without modifying the active job. This remains in-process execution, not a durable queue; no scheduler recovers interrupted jobs unless a later duplicate request dispatches one.

Request body:

```json
{"level": 2}
```

The route authenticates the student and resolves/validates the lesson input before any job write. Global lessons require an explicit level and matching curated content. Student-generated lessons use the stored content and level; alternate-level generation is not supported. Invalid or unavailable input creates no job.

For a global curriculum lesson, `level` is required and must be 1, 2, or 3. The backend resolves the matching entry in `data/global_lesson_content.json` before creating a job. For a student-generated lesson, `level` is optional; if supplied, it must equal the lesson's stored level. Alternate-level generation is not supported. The request never changes lesson ownership or stored content.

The backend obtains the student from the authenticated session.

The job stores the request's explicit `level` in its internal nullable `requested_level` field. It is populated for a global lesson because the level is mandatory; it remains NULL for a student-generated lesson when omitted, whose stored lesson level is authoritative. A supplied student-lesson level must match and is persisted. This internal field is not included in the response.

Response

{
  "success": true,
  "data": {
    "generation_job_id": "JOB_000001",
    "lesson_id": "LES_000001",
    "video_plan_id": null,
    "status": "QUEUED",
    "progress_percent": 0.0
  },
  "error": null
}

The endpoint does not directly return the final MP4.

If a duplicate request finds the existing job still `QUEUED`, it schedules that same job ID while preserving the `409 ACTIVE_VIDEO_JOB_EXISTS` response. The worker's atomic `QUEUED`-to-`PLANNING` claim makes duplicate dispatches idempotent. For any other active status, the request returns `409` without scheduling another worker. A `FAILED` job is not retried automatically; a later explicit request may create and schedule a new job after the prior job is no longer active.

Only one active VIDEO generation job is allowed per `(student_id, lesson_id)` pair. Different students may create independent jobs for the same global lesson. The authenticated session supplies `student_id`; request data never does.

Before planning, the orchestration layer authorizes the lesson for the authenticated student and loads the authoritative database lesson record. It passes the session-derived `student_id` and the authorized record's `lesson_id` as trusted keyword-only planner arguments, separately from validated lesson content and its explicit effective level. The planner does not perform authorization. Gemini output cannot supply or override these IDs. These internal arguments do not add fields to the HTTP request or response.

An active job has one of:

QUEUED
PLANNING
RENDERING_SCENE_PREVIEWS
SCENES_RENDERED
GENERATING_AUDIO
RENDERING_SCENES
GENERATING_SUBTITLES
ASSEMBLING

If an active job already exists, the endpoint returns:

409 CONFLICT

This rule must be enforced atomically under SQLite concurrency; a check-then-create query alone does not satisfy it. Missing or invalid level, missing/ambiguous curated content, or invalid resolved lesson content fails before a job is created. Invalid request level returns the standard `400 INVALID_INPUT` error. Missing or invalid configured content returns the standard `503 VIDEO_INPUT_UNAVAILABLE` error. Global lesson rows remain unchanged; student-generated lessons use their stored content and level.

---

GET "/generation-jobs/{generation_job_id}"

Returns generation status for a job owned by the authenticated student.

Response

{
  "success": true,
  "data": {
    "generation_job_id": "JOB_000001",
    "lesson_id": "LES_000001",
    "video_plan_id": "VPL_000001",
    "job_type": "VIDEO",
    "status": "RENDERING_SCENES",
    "progress_percent": 65.0,
    "error_message": null
  },
  "error": null
}

"video_plan_id" is:

null

while the job has not yet created a video plan.

For a failed planning job, `error_message` remains the existing safe public error code (for example, `AI_GENERATION_FAILED`). Internal video-planner provider diagnostics are written only to server logs and are never included in this response or another student-facing envelope.

Possible statuses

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

No planning-only job status is exposed. Planning may persist a validated plan internally, but it does not mark a job `COMPLETED`. A plan-less job interrupted in `PLANNING` may be recovered once after a later duplicate request acquires the exclusive worker lock; `GenerationJob.planning_recovery_count` durably enforces that limit. A worker invocation automatically advances all normally progressing committed checkpoints; an explicitly invoked worker may resume a persisted active checkpoint only where that stage's verification rules permit. BackgroundTasks is not durable, so there is no automatic recovery after process interruption and no retry after `FAILED`. `COMPLETED` continues to require a validated final MP4.

`RENDERING_SCENE_PREVIEWS` reports silent provisional clip generation using `target_duration`. `SCENES_RENDERED` reports that the validated plan and required preview clips have been persisted and verified; it is an active resumable checkpoint, not a playable final video. The same bounded worker invocation re-verifies this checkpoint before audio generation. `GENERATING_AUDIO` reports audio generation or verification in progress; the status alone does not assert audio completion. `RENDERING_SCENES` is reached only after every scene's correctly owned AUDIO asset and readable WAV pass the measured-duration and `AUDIO_GENERATED` checks defined in DATA_CONTRACTS.md. Step 7F.8 uses the verified persisted audio duration to render separate silent scene clips and advances to `GENERATING_SUBTITLES` only after every correctly owned VIDEO asset, readable MP4, `RENDERED` scene status, and duration check has been verified. `GENERATING_SUBTITLES` reports the SRT generation/reuse and verification stage; only a complete persisted subtitle set advances to `ASSEMBLING`. `ASSEMBLING` covers Step 7F.10's verification of separate scene VIDEO/AUDIO/SUBTITLE pairings, Step 7F.11 final assembly, and Step 7F.12 final validation. It does not alone prove synchronization is complete, imply that assembly has run, or indicate a validated playable video; scene rows report synchronization through `SYNCHRONIZED`. Step 7F.11 may persist a `FINAL_VIDEO` asset while the job remains `ASSEMBLING`. Status responses expose no media path in that state; only `COMPLETED` indicates that the plan-owned final MP4 passed fresh stream/profile/duration and full-decode validation.

---

GET "/lessons/{lesson_id}/video"

Returns video-generation information for the lesson.

Completed response

{
  "success": true,
  "data": {
    "generation_job_id": "JOB_000001",
    "status": "COMPLETED",
    "final_video_path": "generated/students/STU_000001/lessons/LES_000001/final_video.mp4"
  },
  "error": null
}

In-progress response

{
  "success": true,
  "data": {
    "generation_job_id": "JOB_000001",
    "status": "RENDERING_SCENES",
    "final_video_path": null
  },
  "error": null
}

The path is project-relative and is exposed only for a `COMPLETED` job after Step 7F.12 final-MP4 validation. During `ASSEMBLING`, including after the assembler has recorded a `FINAL_VIDEO` asset, this API contract continues to return `final_video_path: null` until that validation and completion commit succeed.

Absolute filesystem paths are never exposed.

The lesson status endpoint selects the latest VIDEO job belonging to the authenticated student for that lesson. A global lesson is readable by any authenticated student; a private lesson remains owner-only. If no job exists, it returns `404 VIDEO_NOT_FOUND`. The completed response exposes only the project-relative path; browser playback must use the protected media route below.

---

GET "/lessons/{lesson_id}/video/media"

Streams the lesson's final MP4 only when the latest job for the authenticated student and lesson is `COMPLETED` and its `FINAL_VIDEO` asset is uniquely associated with that job's video plan, student, and lesson. The plan must belong to the same student and lesson, and the recorded project-relative path, file size, and configured final-video path must match. The route returns `video/mp4` bytes with private, non-cacheable response headers. It returns `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 VIDEO_NOT_FOUND`, `409 VIDEO_NOT_READY`, or a safe `500 VIDEO_ASSET_UNAVAILABLE` error as applicable. Filesystem paths are not returned in errors.

---

GET "/lessons/{lesson_id}/video/subtitles"

Returns a downloadable `application/x-subrip` SRT only for a completed, correctly owned video plan. The backend verifies each synchronized scene and its unique, correctly owned `SUBTITLE` asset, checks the recorded file path and size, parses cues against that scene's measured duration, and combines scene cues in sequence with cumulative scene offsets. The endpoint does not claim word-level alignment. It returns `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 VIDEO_NOT_FOUND`, `409 VIDEO_NOT_READY`, or a safe `500 VIDEO_SUBTITLES_UNAVAILABLE` error as applicable. The file is served as an attachment and is not an absolute filesystem path.

---

GET "/lessons/{lesson_id}/video-plan"

Returns the validated master video plan.

Response

{
  "success": true,
  "data": {
    "video_plan_id": "VPL_000001",
    "lesson_id": "LES_000001",
    "title": "Binary Search Explained",
    "scenes": [
      {
        "scene_id": "SCN_000001",
        "sequence_number": 1,
        "purpose": "Show the initial sorted array.",
        "narration": "Imagine an ordered array...",
        "visuals": [
          {"operation":"CREATE","primitive":{"type":"TEXT","id":"array_label","data":{"text":"Sorted array"},"target":null,"position":{},"style":{},"animation":{"kind":"FADE_IN"},"duration":1.0}}
        ],
        "beats": [
          {"narration":"Imagine an ordered array...","visual_start":0,"visual_end":1,"emphasis_start":0,"emphasis_end":0}
        ],
        "target_duration": 6.0,
        "transitions": [{"action":"RESET","primitive_ids":[]}],
        "emphasis": []
      }
    ]
  },
  "error": null
}

The scene representation must follow the Scene Contract in "DATA_CONTRACTS.md".

Current planner-generated plans include the validated beat metadata defined there. The internal server-generated `beat_timing` map is stored in the existing `VideoPlan.plan_json` for audio/render recovery and is not provider content or part of this API response.

The validated plan's internal `visual_style` and `pacing_preset` selections are stored in the existing `plan_json` and consumed by trusted rendering code. They are intentionally omitted from this API response; request and response schemas are unchanged, and no user override is currently exposed.

Database mapping:

visuals
    ↓
visual_json

transitions
    ↓
transitions_json

emphasis
    ↓
emphasis_json

---

12. Assessment Routes

POST "/lessons/{lesson_id}/assessment"

Creates an assessment for the lesson.

Request body is optional for a student-generated lesson; `level` may be omitted and the persisted lesson level is authoritative. A global structural lesson requires `{ "level": 1 | 2 | 3 }` and a matching validated curated content entry. A supplied level for a student lesson must match its stored level. The backend reconciles curated global concepts into canonical concept/mapping rows atomically with assessment creation, preserving existing concept attributes. Missing curated content or invalid lesson input creates no assessment.

Response

{
  "success": true,
  "data": {
    "assessment_id": "ASM_000001",
    "lesson_id": "LES_000001",
    "student_id": "STU_000001",
    "title": "Binary Search Assessment",
    "total_questions": 5,
    "status": "READY"
  },
  "error": null
}

The assessment belongs to the authenticated student. The backend derives `student_id` from `wh_session`; clients never supply it.

The POST is idempotent per authenticated student and lesson: it returns the existing assessment for that pair when present. Global structural lessons require an explicit `level` request body value (1, 2, or 3); student-generated lessons use their persisted level and reject a conflicting supplied level. Because the existing Assessment schema has no separate level column, the five question `difficulty` values record the source level. Reusing a global assessment at a different level returns `409 ASSESSMENT_LEVEL_CONFLICT`; existing questions are not silently reused across levels. The question set is returned by the subsequent GET endpoint.

---

GET "/assessments/{assessment_id}"

Returns:

- assessment,
- questions,
- question metadata required for answering.

Correct answers are NOT returned before submission.

Each question includes `question_id`, `concept_id`, `question_type`, `question_text`, `options` (only for MCQ), `difficulty`, and `marks`. `difficulty` is the string `"1"`, `"2"`, or `"3"`, matching the source level. It excludes `correct_answer` and `explanation` until the attempt is submitted.

Response data shape:

```json
{
  "assessment": {"assessment_id":"ASM_000001","lesson_id":"LES_000001","student_id":"STU_000001","title":"Lesson Assessment","instructions":"Answer all five questions.","total_questions":5,"status":"READY","created_at":"2026-10-06T10:00:00Z","updated_at":"2026-10-06T10:00:00Z"},
  "questions": [{"question_id":"QUE_000001","concept_id":"CON_000001","question_type":"MCQ","question_text":"...","options":["A","B"],"difficulty":"2","marks":1.0}]
}
```

---

POST "/assessments/{assessment_id}/attempts"

Creates a new attempt.

Response

{
  "success": true,
  "data": {
    "attempt_id": "ATT_000001",
    "assessment_id": "ASM_000001",
    "student_id": "STU_000001",
    "attempt_number": 1,
    "status": "IN_PROGRESS"
  },
  "error": null
}

Submission requires exactly one nonblank answer for every question, with no duplicate question IDs. Missing, duplicate, unknown, or foreign question IDs reject the whole submission without saving answers or completing the attempt.

---

POST "/attempts/{attempt_id}/submit"

Submits an attempt.

Request

{
  "answers": [
    {
      "question_id": "QUE_000001",
      "student_answer": "It is approximately halved"
    },
    {"question_id":"QUE_000002","student_answer":"..."},
    {"question_id":"QUE_000003","student_answer":"..."},
    {"question_id":"QUE_000004","student_answer":"..."},
    {"question_id":"QUE_000005","student_answer":"..."}
  ]
}

Response

{
  "success": true,
  "data": {
    "attempt_id": "ATT_000001",
    "score": 4.0,
    "percentage": 80.0,
    "status": "COMPLETED"
  },
  "error": null
}

Submission performs deterministic server-side evaluation against stored answers. Text answers are trimmed, internal whitespace is collapsed, and comparison ignores case. `CODE_OUTPUT` is trimmed only and compared case-sensitively. Correct answers receive full question marks; incorrect answers receive zero. The server computes score and percentage; the request cannot provide them.

The successful submission transaction persists all answers, attempt totals/status, assessment status, the completion history event, concept-level `Knowledge` updates, and one `KNOWLEDGE_UPDATED` history event per affected concept atomically. It uses the canonical assessment evaluator and the persisted question `concept_id`. An assessment becomes `COMPLETED` after at least one completed attempt and remains available for repeat attempts; each attempt has a separate immutable result. A retry of an already completed attempt is rejected and cannot apply its evidence twice.

Submission sequence:

Answer Evaluation
      ↓
Learning History

The evaluation process is performed by the backend.

---

GET "/attempts/{attempt_id}"

Returns:

- attempt information,
- submitted answers,
- scores,
- evaluation results.

The attempt must belong to the authenticated student.

The response data contains `attempt`, `assessment`, and `answers`. Before completion, answer rows are not persisted and the response does not expose correct answers. After completion, each answer includes `answer_id`, `question_id`, `concept_id`, question text/type/options, the student's answer, correctness, score, feedback, marks, correct answer, and explanation.

---

GET "/students/{student_id}/assessments/history"

Returns previous assessment attempts belonging to the authenticated student. The path `student_id` must match the session identity or the API returns `FORBIDDEN`. Each item includes assessment/lesson identifiers and title, attempt identifier and number, score, percentage, status, and timestamps. In-progress attempts have null score/percentage/completed time. Empty history is an empty array.

---

13. Knowledge Routes

GET "/students/{student_id}/knowledge"

Returns the student's concept knowledge.

Response

{
  "success": true,
  "data": {
    "knowledge": [
      {
        "concept_id": "CON_000001",
        "concept_name": "Binary Search",
        "mastery_score": 0.64,
        "confidence_score": 1.0,
        "status": "DEVELOPING",
        "attempt_count": 5,
        "correct_count": 4
      }
    ]
  },
  "error": null
}

The data comes from the "knowledge" table.

The API does not invent mastery values.

---

GET "/students/{student_id}/knowledge/weak"

Returns concepts currently classified as:

UNKNOWN
WEAK

---

GET "/students/{student_id}/knowledge/graph"

Returns a read-only graph built from global curriculum lessons, the authenticated student's own lessons, persisted lesson-concept mappings, canonical concept relationships, and only that student's knowledge rows. The `student_id` path parameter must match the session; unauthenticated requests return `401 UNAUTHORIZED` and cross-student requests return `403 FORBIDDEN`.

The `data` object is the canonical `KnowledgeGraph` shape in `DATA_CONTRACTS.md`: `{ "nodes": [...], "edges": [...] }`. Global structural lesson nodes expose `level: null`; lesson assessment entry still requires the student to select an explicit curated level. Concepts without a `knowledge` row use `has_evidence: false`, null mastery/confidence, `status: "NO_EVIDENCE"`, and zero counts. This display value is not persisted. Graph reads do not create or repair records. Edges are included only when both endpoints belong to the caller's accessible graph.

---

14. Recommendation Routes

GET "/students/{student_id}/recommendations"

Returns pending recommendations belonging to the authenticated student. The read idempotently materializes currently justified candidates from persisted evidence before returning; new rows and `RECOMMENDATION_CREATED` history events commit together. This documented read-side persistence effect exists because V1 has no separate generation endpoint. It does not call Gemini or change mastery/progress.

Only:

status = PENDING

recommendations are returned.

Each item contains `recommendation_id`, `student_id`, nullable `concept_id`/`concept_name`, nullable `lesson_id`/`lesson_title`, `recommendation_type`, `reason`, `priority`, `status`, `created_at`, and nullable `completed_at`. Labels are joined from canonical concept/lesson rows; a row whose referenced lesson is no longer accessible is omitted. The route uses `wh_session`; the path student ID must be a valid `STU_` ID and match the session. An invalid ID returns `400 INVALID_INPUT`; a different valid student returns `403 FORBIDDEN`.

---

POST "/recommendations/{recommendation_id}/complete"

Marks an owned recommendation as completed. Completion changes only the owned recommendation status and timestamp and appends `RECOMMENDATION_COMPLETED` in the same transaction. It does not imply lesson completion or alter mastery. A later read may create a new recommendation if persisted evidence still justifies the action; completed rows remain as history.

Response

{
  "success": true,
  "data": {
    "recommendation_id": "REC_000001",
    "status": "COMPLETED"
  },
  "error": null
}

---

15. Dashboard Route

GET "/students/{student_id}/dashboard"

Returns the authenticated student's aggregate dashboard state in the standard envelope. A valid student path ID must match the `wh_session` identity; invalid IDs return `400 INVALID_INPUT`, mismatches return `403 FORBIDDEN`, and unauthenticated requests return `401 UNAUTHORIZED`.

The projection reuses the Progress and History services and reads curriculum paths, assessments/attempts, and the student's persisted knowledge. It does not create an independent progress or mastery model. As with recommendation GET, requesting this dashboard idempotently materializes justified recommendations and their creation history events; it creates no progress, assessment, mastery, or learning activity evidence.

The `data` fields are `student_id`, `progress`, `courses`, `learning_paths`, nullable `current_learning`, `recent_activity`, `knowledge_summary`, and `recommendations`. `progress` uses the existing Progress Service response. Each course and path includes IDs/titles and required-lesson totals; paths also include type and nullable `next_lesson`. Recent activity is the five newest persisted history events. Knowledge summary counts this student's existing Knowledge rows by stored status and reports `tracked_concepts`. Recommendations use the item shape documented above.

The database has no enrollment entity. The dashboard therefore labels shared active curriculum and owned paths as available learning paths, not enrolled courses. Course/path completion uses required `LearningPathItem` rows: completed count is the number of required rows whose lesson has at least one persisted `COMPLETED` attempt for this student, and percentage is completed required rows divided by required rows, rounded to one decimal. If no required rows exist, percentage is `null`. Course totals sum required rows across returned paths. Separate overall `progress` retains the established Progress Service denominator of accessible global and own lessons; optional videos do not imply lesson completion. `current_learning` is selected from this student's latest persisted assessment attempt and the corresponding path's in-progress or next required lesson; if no suitable path lesson exists, it identifies the latest attempt lesson as `LAST_ACTIVITY`.

Every value must originate from persisted application state.

---

16. History Route

GET "/students/{student_id}/history"

Returns the authenticated student's append-only learning-history events. Optional query parameters are `limit` (default 20, range 1–100) and `offset` (default 0, non-negative). Results are ordered by `created_at DESC`, then `history_id DESC` for stable pagination. Empty history returns an empty `events` array.

Each event contains `history_id`, `activity_type`, `entity_type`, `entity_id`, parsed `details` from the persisted metadata JSON, and UTC `created_at`. Assessment completion details are the stored attempt number, score, and percentage; assessment-start events contain no result. Pagination metadata contains `limit`, `offset`, `total`, and `has_more`. Only event rows whose `student_id` matches the authenticated session are returned. Invalid path identifiers or pagination values use the standard `INVALID_INPUT` envelope; a mismatched student path returns `FORBIDDEN`.

Events are read from:

learning_history

---

17. HTTP Status Codes

V1 uses:

200 OK
201 Created
400 Bad Request
401 Unauthorized
403 Forbidden
404 Not Found
409 Conflict
422 Unprocessable Entity
500 Internal Server Error

---

18. Error Codes

Canonical error codes:

INVALID_INPUT
UNAUTHORIZED
FORBIDDEN
NOT_FOUND
STUDENT_NOT_FOUND
COURSE_NOT_FOUND
LESSON_NOT_FOUND
ASSESSMENT_NOT_FOUND
ATTEMPT_NOT_FOUND
ASSESSMENT_LEVEL_CONFLICT
GENERATION_JOB_NOT_FOUND
RECOMMENDATION_NOT_FOUND
EMAIL_ALREADY_EXISTS
INVALID_CREDENTIALS
VIDEO_GENERATION_FAILED
VIDEO_INPUT_UNAVAILABLE
AI_GENERATION_FAILED
VALIDATION_FAILED
DATABASE_ERROR
FILE_NOT_FOUND

Additional conflict errors:

ACTIVE_VIDEO_JOB_EXISTS

---

19. Ownership Rule

For every student-owned route:

Request
   ↓
Authenticate session
   ↓
Determine current student
   ↓
Check requested entity ownership
   ↓
Allow / reject

A frontend-provided "student_id" can never override the authenticated session.

For example:

Authenticated:
STU_000001

Requested:
STU_000002

results in:

403 FORBIDDEN

unless the resource is explicitly public/shared by the architecture.

---

20. Route Ownership

Resource| Ownership
Student| authenticated student
Lesson| global when student_id is NULL; otherwise authenticated student
Progress| authenticated student
Video Job| authenticated student
Video Plan| authenticated student
Assessment| authenticated student
Attempt| authenticated student
Knowledge| authenticated student
Recommendation| authenticated student
History| authenticated student
Active Course| public/readable
Predefined Learning Path| public/readable
Personalized Learning Path| authenticated student

---

21. API → Service Mapping

API Router| Service / Operation
"auth.py"| "auth_service.py"
"students.py"| student repository/service operations
"courses.py"| course repository/service operations
"learning_paths.py"| learning-path repository/service operations
"lessons.py"| "lesson_service.py"
"progress.py"| "progress_service.py"
"videos.py"| "video_service.py"
"assessments.py"| "assessment_service.py"
"knowledge.py"| "knowledge_service.py"
"recommendations.py"| "recommendation_service.py"
"dashboard.py"| "dashboard_service.py"
"history.py"| history repository/service operations

Routers must remain thin.

Routers must not contain:

- mastery calculations,
- recommendation algorithms,
- Gemini prompts,
- Manim execution,
- FFmpeg execution,
- direct database business logic.

---

22. Authentication Dependency

Protected routes use the common authentication dependency.

Conceptually:

get_current_student()

performs:

1. read "wh_session",
2. extract authenticated "student_id",
3. verify student exists,
4. verify student is active,
5. return authenticated student.

Unauthenticated requests receive:

401 UNAUTHORIZED

---

23. Lesson Generation Identity Rule

The lesson-generation request intentionally does NOT contain:

student_id

The authoritative identity is:

wh_session
      ↓
authenticated student_id

This prevents a client from generating a lesson under another student's identity.

---

24. Video Generation Identity Rule

The video endpoint obtains the student from the session and permits a lesson when it is global or owned by that student:

lesson.student_id IS NULL
OR
lesson.student_id == authenticated_student_id

before creating a generation job. The resulting generation job remains owned by the authenticated student.

---

25. Assessment Identity Rule

Assessment and attempt endpoints verify:

assessment.student_id == authenticated_student_id

for both student-owned and student-specific assessments of global lessons. Global lesson ownership remains public curriculum access; the generated Assessment and every Attempt are private to the requesting student.

Attempts must also belong to the authenticated student.

---

26. Knowledge Identity Rule

Knowledge endpoints only expose knowledge belonging to:

authenticated_student_id

The client cannot request another student's knowledge by changing the URL.

---

27. API and Database ID Alignment

The following prefixes are canonical:

STU = Student
CRS = Course
LP  = Learning Path
LPI = Learning Path Item
LES = Lesson
CON = Concept
REL = Concept Relationship
KNO = Knowledge
PRG = Lesson Progress
VPL = Video Plan
SCN = Video Scene
JOB = Generation Job
AST = Generated Asset
ASM = Assessment
QUE = Assessment Question
ATT = Assessment Attempt
ANS = Assessment Answer
REC = Recommendation
HIS = Learning History

Examples:

STU_000001
LES_000001
PRG_000001
VPL_000001
SCN_000001
JOB_000001
ASM_000001
ATT_000001
REC_000001

---

28. Video Status Alignment

Generation-job statuses are exactly:

QUEUED
PLANNING
GENERATING_AUDIO
RENDERING_SCENES
GENERATING_SUBTITLES
ASSEMBLING
COMPLETED
FAILED

These values must match "DATABASE_SCHEMA.md" and "DATA_CONTRACTS.md".

Video plan statuses are:

PLANNED
VALIDATED
FAILED

Scene statuses are:

PLANNED
VALIDATED
AUDIO_GENERATED
RENDERED
SYNCHRONIZED
FAILED

---

29. Lesson Status Alignment

Lesson statuses are:

GENERATED
FAILED

The API must NOT return:

READY

because "READY" is not a canonical database status.

---

30. Progress Status Alignment

Progress statuses are:

NOT_STARTED
IN_PROGRESS
COMPLETED

---

31. Assessment Status Alignment

Assessment statuses are:

READY
COMPLETED

Attempt statuses are:

IN_PROGRESS
COMPLETED

---

32. Recommendation Status Alignment

Recommendation statuses are:

PENDING
COMPLETED

Recommendation types are:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

---

33. API Error Mapping

Common mapping:

Condition| HTTP| Error
Missing/invalid request| 400| "INVALID_INPUT"
No active session| 401| "UNAUTHORIZED"
Resource belongs to another student| 403| "FORBIDDEN"
Resource does not exist| 404| appropriate "*_NOT_FOUND"
Active video job already exists| 409| "ACTIVE_VIDEO_JOB_EXISTS"
Schema validation failure| 422| "VALIDATION_FAILED"
All configured lesson providers unavailable or failed| 500| "AI_GENERATION_FAILED"
Video failure| 500| "VIDEO_GENERATION_FAILED"
Missing/invalid resolved lesson input before job creation| 503| "VIDEO_INPUT_UNAVAILABLE"
Database failure| 500| "DATABASE_ERROR"
Missing generated asset| 404/500| "FILE_NOT_FOUND"

---

34. API Freeze Rule

The following cannot be changed silently:

- route paths,
- HTTP methods,
- request field names,
- response field names,
- ID formats,
- status values,
- error codes,
- ownership rules,
- authentication behavior,
- response envelope.

Any required architectural change must first update every affected contract document.

At minimum, affected changes must be reconciled across:

ARCHITECTURE.md
DATABASE_SCHEMA.md
KNOWLEDGE_GRAPH.md
DATA_CONTRACTS.md
API_CONTRACTS.md
MODULES.md
AI_CODE_GENERATION_RULES.md

Only after reconciliation may implementation continue.

---

35. API Contract Completion Rule

The API is considered frozen only when:

Every route
    ↓
has exact method
    ↓
has exact path
    ↓
has exact request contract
    ↓
has exact response contract
    ↓
has exact ownership rule
    ↓
has exact status/error behavior
    ↓
maps to an exact service/module

No coding AI may invent missing API behavior during implementation.
