WH — MODULES.md

1. Purpose

This document defines the exact backend module structure, responsibilities, public functions, inputs, outputs, dependencies, and execution boundaries for WH V1.

The coding agent is an implementation agent only.

It MUST implement the modules exactly according to:

1. "ARCHITECTURE.md"
2. "DATABASE_SCHEMA.md"
3. "KNOWLEDGE_GRAPH.md"
4. "DATA_CONTRACTS.md"
5. "API_CONTRACTS.md"
6. "MODULES.md"
7. "AI_CODE_GENERATION_RULES.md"

No module may independently make architectural decisions.

If a required implementation detail is not defined by these documents, coding must stop and the appropriate source-of-truth document must be updated first.

---

2. Project Structure

WH/
├── backend/
│   ├── main.py
│   │
│   ├── config/
│   │   └── settings.py
│   │
│   ├── database/
│   │   ├── database.py
│   │   ├── models.py
│   │   └── repositories.py
│   │
│   ├── schemas/
│   │   ├── common.py
│   │   ├── auth.py
│   │   ├── lesson.py
│   │   ├── video.py
│   │   ├── assessment.py
│   │   ├── knowledge.py
│   │   ├── progress.py
│   │   └── dashboard.py
│   │
│   ├── api/
│   │   ├── dependencies.py
│   │   ├── auth.py
│   │   ├── students.py
│   │   ├── courses.py
│   │   ├── learning_paths.py
│   │   ├── lessons.py
│   │   ├── progress.py
│   │   ├── videos.py
│   │   ├── assessments.py
│   │   ├── knowledge.py
│   │   ├── recommendations.py
│   │   ├── dashboard.py
│   │   └── history.py
│   │
│   ├── services/
│   │   ├── auth_service.py
│   │   ├── curriculum_service.py
│   │   ├── curriculum_personalization_service.py
│   │   ├── lesson_service.py
│   │   ├── video_service.py
│   │   ├── assessment_service.py
│   │   ├── knowledge_service.py
│   │   ├── history_service.py
│   │   ├── recommendation_service.py
│   │   ├── progress_service.py
│   │   └── dashboard_service.py
│   │
│   ├── ai/
│   │   ├── gemini_client.py
│   │   ├── lesson_generator.py
│   │   └── video_planner.py
│   │
│   ├── video/
│   │   ├── scene_validator.py
│   │   ├── scene_renderer.py
│   │   ├── visual_primitives.py
│   │   ├── scene_preview.py
│   │   ├── tts_engine.py
│   │   ├── audio_stage.py
│   │   ├── scene_render_stage.py
│   │   ├── subtitle_generator.py
│   │   ├── synchronizer.py
│   │   └── ffmpeg_assembler.py
│   │
│   ├── assessment/
│   │   ├── question_generator.py
│   │   └── evaluator.py
│   │
│   ├── knowledge/
│   │   ├── concept_graph.py
│   │   ├── mastery_engine.py
│   │   └── recommendation_engine.py
│   │
│   ├── jobs/
│   │   └── generation_job.py
│   │
│   └── utils/
│       ├── ids.py
│       ├── files.py
│       ├── json_utils.py
│       └── validators.py
│
├── frontend/
├── generated/
│   └── students/
└── docs/

No additional backend module may be introduced during V1 implementation without updating this document.

---

3. Configuration

File

backend/config/settings.py

Responsibilities

- application configuration
- SQLite database path
- generated-files root
- Gemini API key (`GEMINI_API_KEY`; required for Gemini-backed operations)
- optional Gemini alternate API key (`GEMINI_API_KEY_2`)
- optional Gemini third API key (`GEMINI_API_KEY_3`)
- Groq primary task-provider API key slots (`GROQ_API_KEY` through `GROQ_API_KEY_5`; each slot after the first is optional)
- Gemini model configuration
- Groq model (`GROQ_MODEL`) and OpenAI-compatible API base URL (`GROQ_BASE_URL`)
- FFmpeg executable configuration
- Manim configuration
- signed session secret
- application settings

Public function

get_settings() -> Settings

Configuration contains no business logic.

The Gemini and Groq model names are configurable. `GROQ_MODEL` defaults to `openai/gpt-oss-120b`, which the current [Groq model catalogue](https://console.groq.com/docs/models) lists as a production model and whose [model page](https://console.groq.com/docs/model/openai/gpt-oss-120b) lists JSON Object Mode support. Account access and live availability still require a real request. The Groq base URL defaults to `https://api.groq.com/openai/v1`.

Settings load environment variables and the project-root `.env` using the existing `python-dotenv` convention; environment values take precedence. `.env` values are never logged, returned by an API, or sent to the frontend. Groq key slots are optional, trimmed, blank values are skipped, and exact duplicate values are attempted once in slot order. Gemini keys remain configured for eligible task fallbacks and other Gemini-backed modules.

For lesson generation, assessment question generation, and video planning, Groq is primary. `groq_client.py` attempts unique nonblank keys in `GROQ_API_KEY`, `_2`, `_3`, `_4`, `_5` order, explicitly puts each value in the request authorization header, and never logs or returns it. With one distinct key it allows at most two attempts for retryable transport/timeout/transient HTTP failures. With several keys it normally makes one attempt per key; authentication failure may advance to another distinct credential without repeating the failed key. Rate limits are account/model scoped and do not rotate keys to evade quota; one same-key retry is permitted only when Retry-After is present and no more than one second. Longer Retry-After values stop rather than being violated. Account restrictions, model/configuration errors, invalid requests, malformed JSON, transport categories, and provider metadata remain typed/sanitized; permanent request/model errors are not retried. Lesson and assessment tasks invoke one Gemini fallback only for eligible Groq failures; missing local configuration and permanent errors do not invoke that fallback. Video planning uses Groq, then one Gemini fallback for eligible failures, then a deterministic internal planner if external planning fails or is ineligible. Groq's HTTP 400 `json_validate_failed` response is specifically an invalid generated-JSON output, so it permits Gemini fallback without retrying the rejected request. The internal planner uses only validated lesson objective, explanation, level-appropriate concepts, examples, recap points and optional student notes; it emits sequential literal TEXT reveals/updates, uses the current `TEXT` renderer primitive, and runs the same canonical plan and renderability checks. It returns a clear input error rather than inventing content if required lesson sections are absent. It can also be called directly without provider access. All provider and internal output is checked by the task's canonical validator. The Gemini client keeps its existing explicit-key and retry policies. Existing API envelopes remain unchanged; diagnostics do not expose credentials or raw headers.

For local Windows setup, install `requirements.txt` into the intended Python
environment and start the API with
`.\.venv-video\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`.
The full commands and startup side effects are documented in
`docs/LOCAL_DEVELOPMENT_SETUP.md`. The registered video router currently imports
the worker and Manim renderer during app construction, so Manim is a package
import prerequisite even though startup does not render a video. FFmpeg/FFprobe
are external tools used only by media stages.

---

4. Database

File

backend/database/database.py

Responsibilities

- SQLite engine
- SQLAlchemy session factory
- database initialization
- database session lifecycle

Public functions

get_engine() -> Engine

get_db_session() -> Session

init_database() -> None

"get_db_session()" refers exclusively to a SQLAlchemy database session.

It is unrelated to the authentication session stored in the "wh_session" cookie.

---

5. Database Models

File

backend/database/models.py

Contains SQLAlchemy models corresponding exactly to "DATABASE_SCHEMA.md".

Models:

Student
Course
LearningPath
LearningPathItem
Lesson
LessonConcept
Concept
ConceptRelationship
Knowledge
LessonProgress
VideoPlan
VideoScene
GenerationJob
GeneratedAsset
Assessment
AssessmentQuestion
AssessmentAttempt
AssessmentAnswer
Recommendation
LearningHistory

Lesson ownership follows `DATABASE_SCHEMA.md`: `student_id = NULL` denotes a global/shared predefined curriculum lesson; a non-NULL `student_id` denotes a student-owned lesson. Global lessons may be linked from global learning paths. Student-owned lessons are accessible only to their owner.

`Lesson.source_curriculum_lesson_id` links only a private, level-specific derivative to its shared structural curriculum source. `learning_path_id` is not reused for that relationship. See `DATABASE_SCHEMA.md` and Section 8 of `DATA_CONTRACTS.md` for the partial unique index, legacy NULL behavior, and ownership rules.

No additional persistent entity may be introduced without updating "DATABASE_SCHEMA.md".

The "VideoScene" model MUST contain:

scene_id
video_plan_id
lesson_id
sequence_number
purpose
narration
visual_json
target_duration
transitions_json
emphasis_json
actual_duration
status
created_at
updated_at

"scene_type" does not exist in V1.

---

6. Repositories

File

backend/database/repositories.py

Repositories contain database persistence and query operations only.

Repositories MUST NOT:

- call Gemini
- generate prompts
- render Manim
- generate TTS
- execute FFmpeg
- calculate mastery
- generate recommendations
- implement HTTP behavior
- access FastAPI request objects

Repositories use SQLAlchemy models.

Required repository interface

Student

get_student(db: Session, student_id: str) -> Student | None

get_student_by_email(db: Session, email: str) -> Student | None

create_student(
    db: Session,
    student: Student
) -> Student

update_student_last_login(
    db: Session,
    student_id: str,
    last_login_at: datetime
) -> Student

This operation only finds the student by `student_id`, sets `last_login_at`
to the supplied UTC timestamp, persists the change, and returns the updated
`Student`. It does not perform authentication, validate passwords, create
sessions, generate recommendations, or create history events.

`update_student_last_login()` participates in the caller's existing database
transaction. It must not create or commit an independent transaction. The
caller is responsible for commit or rollback. During login, the authentication
service calls this operation after finding the student and verifying the
password. The login flow commits the transaction before creating the
authenticated session or returning success. If the transaction fails, login
must not report successful authentication.

Course

get_courses(db: Session) -> list[Course]

get_course(db: Session, course_id: str) -> Course | None

get_default_course(db: Session) -> Course | None

create_course(db: Session, course: Course) -> Course

Learning Path

get_learning_paths_for_student(
    db: Session,
    student_id: str
) -> list[LearningPath]

get_learning_path(
    db: Session,
    learning_path_id: str
) -> LearningPath | None

get_learning_path_items(
    db: Session,
    learning_path_id: str
) -> list[LearningPathItem]

get_dashboard_path_rows(db: Session, student_id: str) -> list[tuple[LearningPath, Course, LearningPathItem | None, Lesson | None]]

get_predefined_learning_path(
    db: Session,
    course_id: str,
    title: str
) -> LearningPath | None

create_learning_path(db: Session, learning_path: LearningPath) -> LearningPath

Learning Path Item

get_learning_path_item_by_sequence(
    db: Session,
    learning_path_id: str,
    sequence_number: int
) -> LearningPathItem | None

create_learning_path_item(
    db: Session,
    item: LearningPathItem
) -> LearningPathItem

Lesson

create_lesson(
    db: Session,
    lesson: Lesson
) -> Lesson

get_lesson(
    db: Session,
    lesson_id: str
) -> Lesson | None

get_curriculum_lesson(
    db: Session,
    learning_path_id: str,
    topic: str
) -> Lesson | None

get_student_lessons(
    db: Session,
    student_id: str
) -> list[Lesson]

update_lesson_status(
    db: Session,
    lesson_id: str,
    status: str
) -> Lesson

Concepts

get_concept_by_name(
    db: Session,
    normalized_name: str
) -> Concept | None

create_concept(
    db: Session,
    concept: Concept
) -> Concept

get_concept(
    db: Session,
    concept_id: str
) -> Concept | None

create_lesson_concept(
    db: Session,
    lesson_concept: LessonConcept
) -> LessonConcept

get_lesson_concepts(
    db: Session,
    lesson_id: str
) -> list[LessonConcept]

get_accessible_lessons_for_student(db: Session, student_id: str) -> list[Lesson]

get_lesson_concepts_for_lessons(db: Session, lesson_ids: list[str]) -> list[LessonConcept]

get_concepts_by_ids(db: Session, concept_ids: list[str]) -> list[Concept]

Concept Relationships

get_concept_relationships(
    db: Session,
    concept_id: str
) -> list[ConceptRelationship]

get_concept_relationships_for_concepts(db: Session, concept_ids: list[str]) -> list[ConceptRelationship]

create_concept_relationship(
    db: Session,
    relationship: ConceptRelationship
) -> ConceptRelationship

Knowledge

get_student_knowledge_item(
    db: Session,
    student_id: str,
    concept_id: str
) -> Knowledge | None

get_student_knowledge(
    db: Session,
    student_id: str
) -> list[Knowledge]

create_knowledge(
    db: Session,
    knowledge: Knowledge
) -> Knowledge

update_knowledge(
    db: Session,
    knowledge: Knowledge
) -> Knowledge

Lesson Progress

get_lesson_progress(
    db: Session,
    student_id: str,
    lesson_id: str
) -> LessonProgress | None

create_lesson_progress(
    db: Session,
    progress: LessonProgress
) -> LessonProgress

update_lesson_progress(
    db: Session,
    progress: LessonProgress
) -> LessonProgress

get_student_history_page(db: Session, student_id: str, limit: int, offset: int) -> tuple[list[LearningHistory], int]

get_student_completed_video_lesson_ids(db: Session, student_id: str) -> set[str]

get_student_assessment_progress_rows(db: Session, student_id: str) -> list[tuple[Assessment, AssessmentAttempt | None, Lesson]]

Video Plan

create_video_plan(
    db: Session,
    video_plan: VideoPlan
) -> VideoPlan

get_video_plan(
    db: Session,
    video_plan_id: str
) -> VideoPlan | None

get_video_plan_for_lesson(
    db: Session,
    student_id: str,
    lesson_id: str
) -> VideoPlan | None

update_video_plan_status(
    db: Session,
    video_plan_id: str,
    status: str
) -> VideoPlan

Video Scenes

create_video_scene(
    db: Session,
    scene: VideoScene
) -> VideoScene

get_video_scenes(
    db: Session,
    video_plan_id: str
) -> list[VideoScene]

update_video_scene(
    db: Session,
    scene: VideoScene
) -> VideoScene

Generation Jobs

create_generation_job(
    db: Session,
    job: GenerationJob
) -> GenerationJob

get_generation_job(
    db: Session,
    generation_job_id: str
) -> GenerationJob | None

get_active_video_job(
    db: Session,
    student_id: str,
    lesson_id: str
) -> GenerationJob | None

update_generation_job(
    db: Session,
    job: GenerationJob
) -> GenerationJob

Generated Assets

create_generated_asset(
    db: Session,
    asset: GeneratedAsset
) -> GeneratedAsset

get_lesson_assets(
    db: Session,
    lesson_id: str
) -> list[GeneratedAsset]

Assessments

create_assessment(
    db: Session,
    assessment: Assessment
) -> Assessment

get_assessment(
    db: Session,
    assessment_id: str
) -> Assessment | None

get_assessment_for_lesson(
    db: Session,
    lesson_id: str
) -> Assessment | None

get_assessment_for_student_lesson(
    db: Session,
    student_id: str,
    lesson_id: str
) -> Assessment | None

get_assessment_attempts(
    db: Session,
    assessment_id: str
) -> list[AssessmentAttempt]

get_student_assessment_history(
    db: Session,
    student_id: str
) -> list[tuple[Assessment, AssessmentAttempt, Lesson]]

update_assessment(
    db: Session,
    assessment: Assessment
) -> Assessment

Assessment Questions

create_assessment_question(
    db: Session,
    question: AssessmentQuestion
) -> AssessmentQuestion

get_assessment_questions(
    db: Session,
    assessment_id: str
) -> list[AssessmentQuestion]

Attempts

create_assessment_attempt(
    db: Session,
    attempt: AssessmentAttempt
) -> AssessmentAttempt

get_assessment_attempt(
    db: Session,
    attempt_id: str
) -> AssessmentAttempt | None

get_next_attempt_number(
    db: Session,
    assessment_id: str
) -> int

update_assessment_attempt(
    db: Session,
    attempt: AssessmentAttempt
) -> AssessmentAttempt

Answers

create_assessment_answer(
    db: Session,
    answer: AssessmentAnswer
) -> AssessmentAnswer

get_attempt_answers(
    db: Session,
    attempt_id: str
) -> list[AssessmentAnswer]

Recommendations

create_recommendation(
    db: Session,
    recommendation: Recommendation
) -> Recommendation

get_student_recommendations(
    db: Session,
    student_id: str
) -> list[Recommendation]

get_recommendation_records(
    db: Session,
    student_id: str,
    *,
    pending_only: bool = False
) -> list[tuple[Recommendation, Lesson | None, Concept | None]]

get_pending_recommendation(
    db: Session,
    student_id: str,
    recommendation_type: str,
    concept_id: str | None,
    lesson_id: str | None
) -> Recommendation | None

get_recommendation(
    db: Session,
    recommendation_id: str
) -> Recommendation | None

update_recommendation(
    db: Session,
    recommendation: Recommendation
) -> Recommendation

Learning History

create_history_event(
    db: Session,
    history: LearningHistory
) -> LearningHistory

get_student_history(
    db: Session,
    student_id: str
) -> list[LearningHistory]

Repository commits are controlled by the service layer unless the operation is explicitly defined as an atomic repository operation.

---

7. Common Schemas

File

backend/schemas/common.py

Contains:

- standard API response
- standard error
- shared validation types

Standard successful response:

{
  "success": true,
  "data": {},
  "error": null
}

Standard error response:

{
  "success": false,
  "data": null,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message."
  }
}

---

8. Authentication Schemas

File

backend/schemas/auth.py

Contains:

- registration request/response
- login request/response
- logout response

Passwords are accepted only as input.

Passwords and password hashes are never returned by the API.

Authentication uses the signed "wh_session" cookie.

---

9. Lesson Schemas

File

backend/schemas/lesson.py

Contains:

- lesson generation request
- lesson response
- lesson detail
- lesson list
- structured lesson-provider output

Level is restricted to:

1
2
3

Lesson generation request:

{
  "topic": "Binary Search",
  "level": 2,
  "student_input": "I understand arrays but don't understand why binary search is logarithmic.",
  "notes": "Explain using a visual example."
}

The request does not contain an authoritative "student_id".

The authenticated session supplies the student identity.

---

10. Video Schemas

File

backend/schemas/video.py

Contains:

- video-generation response
- generation-job response
- video-plan response
- scene contract
- visual primitive contract

The persisted domain scene contract and separate provider-response shape are defined in `DATA_CONTRACTS.md` Sections 13–15. The provider response omits Python-owned identity and sequence fields.

Database mapping:

visuals      → visual_json
transitions  → transitions_json
emphasis     → emphasis_json

No "scene_type" field exists.

The canonical visual primitive types and object shape are defined in `DATA_CONTRACTS.md` Sections 17–19. This schema defines no alternate inventory.

---

11. Assessment Schemas

File

backend/schemas/assessment.py

Contains:

- assessment
- question
- attempt
- answer
- submission
- evaluation result

Question types:

MCQ
FILL_BLANK
SHORT_ANSWER
CODE_OUTPUT

Every assessment question has exactly one authoritative "concept_id".

V1 does not divide one question's marks across multiple concepts.

---

12. Knowledge Schemas

File

backend/schemas/knowledge.py

Contains:

- knowledge item
- knowledge list
- evidence
- recommendation-related knowledge data

Mastery:

0.00–0.24 UNKNOWN
0.25–0.49 WEAK
0.50–0.74 DEVELOPING
0.75–0.89 STRONG
0.90–1.00 MASTERED

---

13. Dashboard Schemas

File

backend/schemas/dashboard.py

Contains dashboard response structures.

Dashboard data must be derived from authoritative database/service state.

Dashboard schemas must not invent independent knowledge calculations.

---

14. API Dependencies

File

backend/api/dependencies.py

Responsibilities:

- authentication dependency
- current student identification
- ownership validation

Public functions:

get_current_student_id(
    request: Request
) -> str

GET /students/me is implemented by the student API router using the authenticated student ID from this dependency and the student lookup operation. It returns the current student's safe profile fields and never returns `password_hash`.

require_student_access(
    current_student_id: str,
    requested_student_id: str
) -> None

Authentication identity comes from:

wh_session

Unauthenticated access to protected routes fails.

---

15. Authentication API

File

backend/api/auth.py

Routes:

POST /auth/register
POST /auth/login
POST /auth/logout

Routers only:

1. validate request
2. obtain database session
3. call service
4. set/clear session where applicable
5. return standard response

No authentication business logic is implemented directly in the router.

---

16. Student API

File

backend/api/students.py

Route:

GET /students/me
GET /students/{student_id}

`GET /students/me` returns the authenticated student's safe profile using `get_current_student_id(request)` and the student repository lookup; it requires no student ID in the request. `GET /students/{student_id}` also requires ownership validation.

---

Curriculum Initialization

File

backend/services/curriculum_service.py

Public function:

initialize_default_curriculum(db: Session) -> None

resolve_global_lesson_content(
    db: Session,
    lesson_id: str,
    level: int
) -> tuple[dict, str]

Responsibilities:

- create the global Data Structures course when absent
- create its global PREDEFINED learning path when absent
- create its global curriculum lessons and ordered learning-path items when absent
- keep every curriculum lesson's `student_id`, `level`, `objective`, `original_input`, `notes`, `lesson_json`, and `status` NULL
- preserve the frozen curriculum topics and sequence numbers
- use stable database lookups; never use process-local counters as identity
- make repeated calls idempotent and avoid duplicate logical curriculum records
- perform no HTTP or authentication work and make no Gemini calls
- resolve curated content only for an existing global lesson and explicit level 1, 2, or 3
- validate curated lesson content with the existing `GeminiLessonContent` schema and verify its topic, title, and level against the curriculum row and requested level
- return `(validated_lesson_content, content_version)` without changing database records
- reject missing coverage, duplicate JSON keys or lesson-level entries, malformed source data, invalid content, and student-owned lesson IDs with controlled errors

Stable identities used for lookup are the course's canonical title with `created_by IS NULL`; the predefined path's `(course_id, title, student_id IS NULL, path_type = PREDEFINED)`; each curriculum lesson's `(learning_path_id, topic)`; and each path item `(learning_path_id, sequence_number)`. Existing IDs are reused. New IDs come from the existing per-entity ID generator.

The operation participates in its caller's transaction and does not commit or create an independent transaction. The application startup caller commits on success and rolls back on failure. Repository functions remain persistence-only.

Curriculum personalization is owned by `backend/services/curriculum_personalization_service.py`, not by curriculum initialization. Public function:

```python
personalize_curriculum_lesson(
    db: Session, student_id: str, curriculum_lesson_id: str, level: int
) -> dict
```

It validates the authenticated student and shared predefined source, reuses only a valid owned derivative for the exact source/level, otherwise uses exact curated content or the existing lesson generator, validates content and canonical concept mappings, and transactionally saves the derivative, mappings, and history. It does not create progress, assessments, video jobs, or external-research claims. Corrupt matching content is an explicit error; it is never overwritten. The API route `POST /curriculum-lessons/{curriculum_lesson_id}/personalize` supplies the session owner and strict level-only request.

The curated source is `data/global_lesson_content.json`; its schema, controlled error codes, version identity rules, and current partial coverage are defined in `DATA_CONTRACTS.md`. The resolver never infers a level and does not call Gemini.

Application startup first initializes the database schema, opens a database session, calls `initialize_default_curriculum(db)`, then commits or rolls back that caller-owned transaction.

---

17. Course API

File

backend/api/courses.py

Routes:

GET /courses
GET /courses/{course_id}

---

18. Learning Path API

File

backend/api/learning_paths.py

Routes:

GET /students/{student_id}/learning-paths
GET /learning-paths/{learning_path_id}

Predefined learning paths have:

student_id = NULL
path_type = PREDEFINED

Personalized student paths are ownership-controlled.

---

19. Lesson API

File

backend/api/lessons.py

Routes:

POST /lessons/generate
POST /curriculum-lessons/{curriculum_lesson_id}/personalize
GET /lessons/{lesson_id}
GET /students/{student_id}/lessons

The generation request does not contain an authoritative student ID.

The current authenticated student is used.

`GET /lessons/{lesson_id}` may return a global curriculum lesson (`student_id = NULL`) or a student-owned lesson belonging to the authenticated student. `GET /students/{student_id}/lessons` lists only lessons owned by that authenticated student; it does not convert global curriculum lessons into student-owned records.

The personalization endpoint accepts only `CurriculumPersonalizationRequest(level=1|2|3)`, derives the student from the session, and delegates to `personalize_curriculum_lesson`. It returns the standard envelope with the source curriculum ID, reuse flag, and serialized private derivative. The generator/schema and source rules are defined by `DATA_CONTRACTS.md`; this route does not modify the shared source lesson or create an assessment, progress row, or video job.

---

20. Progress API

File

backend/api/progress.py

Routes:

GET /students/{student_id}/progress
GET /students/{student_id}/lessons/{lesson_id}/progress
PUT /students/{student_id}/lessons/{lesson_id}/progress

Ownership validation is required. The aggregate route projects accessible global and student-owned lesson totals, persisted completed assessments/attempts, and final-validated video jobs. Per-lesson reads are read-only when no LessonProgress row exists. Completion claims are checked against persisted assessment/video records; the service owns progress status and percentage calculation.

---

21. Video API

File

backend/api/videos.py

Routes:

POST /lessons/{lesson_id}/video
GET /generation-jobs/{generation_job_id}
GET /lessons/{lesson_id}/video
GET /lessons/{lesson_id}/video-plan

The currently implemented job foundation exposes the POST route and the ownership-checked `GET /generation-jobs/{generation_job_id}` route. The lesson video and video-plan retrieval routes remain part of the end-to-end contract and are deferred until their job/plan data is produced by the complete pipeline.

The POST route creates one active video generation job per `(student_id, lesson_id)` pair.

Different students may independently request a video for the same global lesson.

Active statuses:

QUEUED
PLANNING
RENDERING_SCENE_PREVIEWS
SCENES_RENDERED
GENERATING_AUDIO
RENDERING_SCENES
GENERATING_SUBTITLES
ASSEMBLING

Duplicate active job:

409 ACTIVE_VIDEO_JOB_EXISTS

---

22. Assessment API

File

backend/api/assessments.py

Routes:

POST /lessons/{lesson_id}/assessment
GET /assessments/{assessment_id}
POST /assessments/{assessment_id}/attempts
POST /attempts/{attempt_id}/submit
GET /attempts/{attempt_id}
GET /students/{student_id}/assessments/history

Correct answers must not be returned by the GET assessment endpoint before submission.

---

23. Knowledge API

File

backend/api/knowledge.py

Routes:

GET /students/{student_id}/knowledge
GET /students/{student_id}/knowledge/weak

Ownership validation is required.

---

24. Recommendation API

File

backend/api/recommendations.py

Routes:

GET /students/{student_id}/recommendations
POST /recommendations/{recommendation_id}/complete

Ownership validation is required.

---

25. Dashboard API

File

backend/api/dashboard.py

Route:

GET /students/{student_id}/dashboard

Ownership validation is required.

---

26. History API

File

backend/api/history.py

Route:

GET /students/{student_id}/history

Ownership validation is required. Optional `limit` (1–100, default 20) and `offset` (non-negative, default 0) parameters return deterministic newest-first pages from append-only LearningHistory rows. Service parses each row's JSON metadata into `details`; it does not synthesize events.

Service: `backend/services/history_service.py`

Public function:

get_student_history(db: Session, student_id: str, *, limit: int = 20, offset: int = 0) -> dict

---

27. Authentication Service

File

backend/services/auth_service.py

Responsibilities:

- password hashing
- password verification
- registration
- login validation
- student lookup

Public functions:

register_student(
    db: Session,
    name: str,
    email: str,
    password: str
) -> Student

authenticate_student(
    db: Session,
    email: str,
    password: str
) -> Student

Password hashing:

PBKDF2-HMAC-SHA256
iterations = 600000
salt = 16 random bytes
derived key = 32 bytes

Stored format:

pbkdf2_sha256$600000$<base64_salt>$<base64_hash>

---

28. Lesson Service

File

backend/services/lesson_service.py

Responsibilities:

- lesson generation orchestration
- lesson persistence
- concept normalization/mapping
- lesson status management
- lesson history creation

Public function:

create_lesson(
    db: Session,
    student_id: str,
    topic: str,
    level: int,
    student_input: str | None,
    notes: str | None
) -> Lesson

This service operation is for student-owned generated lessons. `student_id` is the authenticated student's ID. Global predefined curriculum lessons have `student_id = NULL` and are managed as shared curriculum records, not as student-generated lessons.

Execution:

Lesson Service
 ↓
AI Lesson Generator
 ↓
validate lesson-provider output
 ↓
create/reuse canonical concepts
 ↓
create lesson
 ↓
create lesson_concepts
 ↓
persist lesson
 ↓
create history event

The service validates every proposed concept's `difficulty` before persistence. If it is missing or outside `FOUNDATIONAL`, `INTERMEDIATE`, or `ADVANCED`, generation fails and the transaction must roll back so no partial lesson, concept, mapping, or history records remain. Existing normalized concepts are reused without changing any stored fields, including `difficulty`.

The service owns persistence.

The AI layer does not write to the database.

Concept names use the canonical trim/lowercase/collapse-whitespace lookup value for newly created rows, so the existing unique `concepts.name` constraint protects concurrent normalized-name creation without a schema change. If SQLite reports a name collision or a transient writer lock during that insert, the service may retry the transaction and reuse the committed concept; its stored fields, including `difficulty`, remain authoritative.

The persisted `lesson_json` follows the snapshot rule in `DATA_CONTRACTS.md`: it preserves the original validated provider result, including a proposed difficulty that differs from a reused Concept's stored difficulty. Consumers needing canonical difficulty use the database Concept record.

Database writes share one transaction. Lesson files are first written to a unique staging directory and atomically renamed into the lesson directory before the database commit; on an ordinary failure, the service compensates by removing staged or published output when it can confirm that no lesson row committed. If a commit raises after the database may have committed, the service checks for the lesson row and preserves/returns the lesson when found. If the database outcome cannot be determined, it preserves the published directory rather than risk deleting files for a committed lesson, then reports persistence failure. SQLite and filesystem operations are not one atomic transaction: process termination can leave a staging directory or a published directory without a committed row, and failed cleanup can leave artifacts. Recovery from those crash remnants is not automatic in V1.

---

29. AI Lesson Generator

File

backend/ai/lesson_generator.py

Responsibilities:

- construct educational lesson prompt
- provide student/topic/level context
- request structured lesson content
- validate returned educational data
- require and validate each proposed concept's `difficulty` as `FOUNDATIONAL`, `INTERMEDIATE`, or `ADVANCED`

Public function:

generate_lesson_content(
    student_id: str,
    topic: str,
    level: int,
    student_input: str | None,
    notes: str | None
) -> dict

It does not write to the database.

It does not create IDs.

It does not modify knowledge.

The generator tries Groq first and may use the configured Gemini fallback only under the conditions stated in the configuration section above. Both outputs follow the provider-independent Lesson Generation Content Contract in `DATA_CONTRACTS.md`, including its four JSON-compatible arrays `examples`, `important_points`, `visual_requirements`, and `assessment_points`. Phase 4 preserves their contents without item-level semantics. `visual_requirements` is not executable rendering input, and `assessment_points` is not an assessment-question contract. Both providers' content is validated with the same existing lesson schema and request-alignment checks before return. This module does not persist concepts; the service reuses existing concepts without changing stored difficulty.

---

30. Lesson AI Provider Clients

Gemini client file: `backend/ai/gemini_client.py`

Responsibilities:

- Gemini SDK initialization and request execution
- Gemini structured response retrieval
- bounded primary/alternate-key failover

Public function: `generate_structured_content(prompt: str, response_schema: type) -> dict`

The Gemini client contains no educational business rules. It uses Google's `google-genai` dependency (`google-genai>=2.25,<3`).

Groq structured-output client file: `backend/ai/groq_client.py`

Responsibilities:

- make server-side structured-output requests for lesson, assessment, and video-planning tasks using existing `httpx` and five ordered optional key slots
- request JSON-object output and parse one JSON object
- enforce the configured timeout and bounded retry policy
- convert provider/transport failures to sanitized typed errors

Public function: `generate_structured_content(prompt: str, response_schema: type) -> dict`

The Groq client has no lesson-persistence or authentication responsibility. JSON Object Mode supplies JSON syntax, not WH schema conformance; each caller performs its task-specific canonical validation. Groq uses the existing `httpx` dependency; no Groq SDK or dependency was added. It serves lesson generation, assessment question generation, and video planning as the primary provider. The video planner classifies the provider code `json_validate_failed` from HTTP 400 as an invalid generated-JSON output, allowing task-level Gemini fallback; it does not retry the same request. Other permanent request errors remain non-fallback-eligible for Gemini. Video planning can continue to its deterministic, validated internal planner when provider fallback is unavailable or fails.

For video planning, `video_planner.py` attaches an allowlisted diagnostic chain to planning failures. It distinguishes Groq request, parse, proposal-validation, Gemini request/parse/validation, and internal canonical-validation failures; provider metadata and validation issue paths remain bounded and sanitized. The worker persists allowlisted planner diagnostics through `backend/video/planner_diagnostics.py`; they are separate from `GenerationJob.error_message` and public API responses. Public `error_message` remains the canonical safe error code. Prompt/lesson content, student notes, secrets, headers, raw response bodies, and raw exceptions must not be logged. The deterministic planner uses only source lesson text and the current TEXT visual renderer; it does not produce executable code or unsupported primitive types. Student notes are carried from the authorized lesson record and treated as untrusted educational data.

---

31. Video Planner

File

backend/ai/video_planner.py

Responsibilities:

- create generic video plan from lesson content
- select visual primitives
- return an ordered scene proposal (Python assigns canonical IDs and sequence numbers)
- generate narration
- generate transitions
- generate emphasis

Public function:

create_video_plan(
    lesson: dict,
    *,
    student_id: str,
    lesson_id: str,
    student_notes: str | None = None
) -> dict

create_internal_video_plan(
    lesson: dict,
    *,
    student_id: str,
    lesson_id: str,
    student_notes: str | None = None
) -> dict

The planner tries Groq first, then one eligible Gemini fallback, then the deterministic internal planner if provider planning cannot produce a valid proposal. Both providers and the internal planner produce the provider-response shape defined in `DATA_CONTRACTS.md`: required title/scenes, optional paired closed `visual_style` and `pacing_preset` selections, and ordered scenes with narration/action beats. The internal planner uses validated objective, explanation, concepts appropriate to level, examples, recap points, and optional owner-supplied notes; it emits only sequential literal TEXT creates/updates, and its public `create_internal_video_plan` function makes no provider calls. Insufficient source content fails clearly. Every proposal passes the same renderability and canonical validators. New planner proposals that omit both selections receive `REFERENCE_EDITORIAL`/`BALANCED`; legacy persisted plans without either selection retain `CLEAN_EDITORIAL`/`BALANCED`. Partial or unknown selections fail validation. The style selection is stored in the existing `VideoPlan.plan_json`, with no schema migration and no API response change. The current endpoint has no user style override. Each beat links narration to a declarative ordered visual action group; Python validates operation order and beat metadata. A visibly changing UPDATE is timed as the beat's one visual action; a no-op or metadata-only update is immediate. The prompt's supported-renderer list comes from `backend/video/visual_primitives.py:RENDERABLE_PRIMITIVES`; `STACK_ACTION` is explicitly allowed in the ordered visual list only for validated stack PUSH/POP. Do not maintain a competing primitive inventory. Unsupported types are rejected before plan persistence. Structural validation does not prove factual or semantic agreement between narration and visuals; review is still required. `lesson` contains validated educational content and its explicit effective level. The orchestration layer supplies `student_id` from the authenticated `wh_session` context, `lesson_id` and optional `student_notes` from the authorized database lesson record, after performing authorization. The planner does not authenticate or authorize; it passes trusted IDs to `validate_video_plan(provider_proposal, student_id, lesson_id)`. Provider output cannot supply or override them. The persisted domain plan is a separate Python-owned shape. Global content resolution uses the version-controlled `data/global_lesson_content.json` source and rules in `DATA_CONTRACTS.md`; student-generated lessons use their stored content and level. Missing or invalid input must fail before a generation job is created.

This AI function is distinct from the persistence repository operation `backend/database/repositories.py:create_video_plan(db, video_plan) -> VideoPlan` documented above. It adds no database or HTTP responsibility. The opt-in Gemini smoke-test evidence and artifact rule is defined in `VIDEO_QUALITY_SPECIFICATION.md`.

It does not generate:

- Python code
- Manim code
- FFmpeg commands
- executable code

It must remain topic-generic.

---

32. Scene Validator

File

backend/video/scene_validator.py

Responsibilities:

- validate video-plan structure
- validate scene structure
- validate visual primitives
- validate duration values
- validate visual references
- reject unsupported primitive types
- validate scene ordering

Public function:

validate_video_plan(
    video_plan: dict,
    student_id: str,
    lesson_id: str
) -> dict

Validation failure stops video execution.

The validator rejects provider-supplied server-owned fields, verifies the proposed scenes and visual references, assigns canonical `VPL_`/`SCN_` IDs and consecutive one-based sequence numbers in array order, and returns the persisted-domain shape. For beat plans it validates exact beat fields, ordered visual/emphasis ranges, the flattened narration projection, and exactly one timed action per beat. It validates STACK's typed `STACK_ACTION` against the live item state at the operation position; empty POP, blank stack strings, and inconsistent before/action/after states fail. Scene and plan statuses are assigned by Python. It enforces the exact operation and boundary structures in `DATA_CONTRACTS.md` Sections 19.1–19.2 and all per-type `data` plus shared `position`, `style`, and `animation` schemas in Sections 18–18.1, including operation compatibility, ordered live plan-scoped references, unique IDs, and strict rejection of unknown/missing fields. It checks target dependencies at each operation position, rejects removal of a referenced target, and rejects a `CARRY` that is not transitively dependency-closed; it never expands the CARRY list. `RESET` clears all scene-level state without dependency-closure checks. These rules are defined canonically in `DATA_CONTRACTS.md` Sections 18–19.1. It must never execute provider-supplied code.

No invalid scene may reach Manim.

---

33. Visual Primitives

Cross-module video quality gates, lifecycle expectations, synchronization checks, and QA requirements are defined in [VIDEO_QUALITY_SPECIFICATION.md](VIDEO_QUALITY_SPECIFICATION.md). Existing module signatures and boundaries remain authoritative.

File

backend/video/visual_primitives.py

Use only the primitive types and object shape in `DATA_CONTRACTS.md` Sections 17–19, including exact nested payload schemas and shared property defaults; that document is the canonical inventory and schema source.

Responsibilities:

- interpret generic visual instructions
- expose renderer-compatible operations
- maintain visual object identity
- support object continuity between scene states
- publish the renderer capability through the single `RENDERABLE_PRIMITIVES` constant consumed by planning and worker preflight
- implement reusable, type-driven compositions and trusted palettes for the selected render profiles; profile names never select topic-specific code paths
- render STACK as vertical labeled boxes in bottom-to-top order with a visible TOP indicator, and apply PUSH/POP only through validated `STACK_ACTION`
- render `LINKED_LIST` as ordered DATA/NEXT cells joined by forward arrows with HEAD and NULL markers; GROW reveals the markers, nodes, connectors, and tail in order, and a timed visible UPDATE transitions to the validated replacement definition
- treat `CODE.lines` as literal display content only; the renderer uses a safe text path without markup interpretation and never executes or uses the content to construct dynamic source

No topic-specific branches are allowed.

Forbidden:

if topic == "binary_search":
    ...

The primitive system operates on generic scene instructions.

---

34. Scene Renderer

File

backend/video/scene_renderer.py

Responsibilities:

- construct Manim scenes
- execute validated visual primitives
- render individual scenes
- reconstruct carried visual continuity from transient serialized primitive state
- save scene MP4

Public function:

render_scene(
    scene: dict,
    output_path: str,
    duration: float,
    *,
    initial_visual_state: dict[str, dict],
    beat_timing: list[dict] | None = None,
    visual_style: str = "CLEAN_EDITORIAL",
    pacing_preset: str = "BALANCED"
) -> tuple[str, dict[str, dict]]

The input state maps live plan-scoped primitive IDs to complete current primitive definitions in the canonical Section 17 shape in `DATA_CONTRACTS.md`. The first scene receives an empty mapping. The return contains the rendered video path and the outgoing serialized state: exactly the definitions selected by `CARRY`, or an empty mapping after `RESET`. The caller owns this state for one plan invocation and must not advance it after failure.

Each call creates a fresh Manim Scene and reconstructs its initial visible objects from validated serialized definitions. Carried objects begin already visible; reconstruction alone does not replay their entrance animations. Manim objects must not be shared between Scene instances, and module-global mutable render state is forbidden. Inputs must be a scene from the validated plan plus state from trusted orchestration. Invalid input, unsupported primitives/operations, or render failures return no successful path/state result; clean up partial output where safely possible and propagate the failure. Never silently omit unsupported content.

The incoming state must contain the complete, transitively dependency-closed definitions selected by the prior `CARRY`. Do not accept or emit dangling top-level `target` references; do not automatically add dependencies to the boundary list. `RESET` produces empty outgoing state. The exact dependency rules are canonical in `DATA_CONTRACTS.md` Section 19.1.

`visual_style` and `pacing_preset` select the closed trusted profiles in `DATA_CONTRACTS.md`; legacy plans use the defaults shown. Profiles combine application-owned palettes, card geometry, typography where configured, and restrained motifs; primitive mappings provide fixed reusable subject representations (for example, the line-numbered CODE panel and Linked List node chain). Linked List GROW reveals the head, nodes, connectors, and tail in order. A visible UPDATE is a beat's timed action and transitions from the existing primitive to its complete validated replacement; metadata-only/no-op updates are immediate. Pacing changes visual action/hold fractions only. `beat_timing` is omitted for legacy plans and provisional silent previews. For current beat-based final scene rendering it is supplied by trusted orchestration from server-generated intervals in the existing `VideoPlan.plan_json` checkpoint. It has one interval per beat and is verified against the combined scene audio duration. The renderer animates within the selected fraction, holds the resulting state through the rest of each measured interval, and starts the next beat on its measured boundary. It never uses planner estimates or subtitle-proportional timing as substitutes. The canonical profile, interval, and beat shapes are defined only in `DATA_CONTRACTS.md`.

Manim is mandatory.

The renderer does not import or use:

threads_json_video.py

That file is only a visual-quality reference from previous development.

---

35. TTS Engine

File

backend/video/tts_engine.py

Responsibilities:

- generate narration audio
- measure actual audio duration

Implementation:

pyttsx3
Windows SAPI

Public function:

generate_audio(
    scene_id: str,
    narration: str,
    output_path: str
) -> dict

Return:

{
  "audio_path": "project-relative/path.wav",
  "actual_duration": 7.4
}

Actual TTS duration is authoritative.

"target_duration" from Gemini is only a planning target.

The implementation writes through a same-directory temporary WAV, validates readable WAV metadata and the probed audio stream/duration, and refuses to overwrite an existing destination. It returns the project-relative published path and duration measured from the file. Required dependency: `pyttsx3>=2.90,<3`.

---

35.1 Audio Stage

File

backend/video/audio_stage.py

Responsibilities:

- resolve persisted job, plan, and ordered scene ownership
- synthesize each current plan's narration beats separately with the existing TTS function, measure the WAVs, and concatenate them in order into the existing single combined per-scene AUDIO WAV
- use the legacy one-call narration path for stored plans without beat metadata
- reuse only verified audio asset/file/timing records and preserve valid completed scenes during partial recovery
- persist each `AUDIO` GeneratedAsset and `VideoScene.actual_duration/status` together
- store measured beat intervals in the existing `VideoPlan.plan_json` field in the same scene transaction; do not add a column, asset type, or per-beat asset
- reverify the complete audio set before advancing to `RENDERING_SCENES`
- serialize same-job local audio work and preserve unrecorded files

Public function:

```python
generate_or_verify_scene_audio(db: Session, generation_job_id: str) -> None
```

Path, ownership, duration tolerance, interruption, and orphan rules are canonical in `DATA_CONTRACTS.md`. For beat audio, the combined WAV duration must match the sum of separately measured segment durations within 0.05 seconds. This module does not render video, generate subtitles, synchronize, assemble, or complete a job.

---

35.2 Audio-Duration Scene Render Stage

File

backend/video/scene_render_stage.py

Responsibilities:

- load the persisted validated plan and verify ordered scene/job/plan ownership
- reverify each AUDIO asset, readable WAV, and persisted `actual_duration`
- pass server-measured per-beat intervals to rendering for beat-based plans
- preflight renderer-supported primitives before publishing outputs
- render scenes in sequence using the freshly measured audio duration and existing `scene_renderer.render_scene`
- pass serialized CARRY/RESET state between scenes; never share Manim objects
- persist each scene VIDEO asset with `VideoScene.status = RENDERED` in one transaction
- safely reuse only matching persisted outputs; preserve and reject unrecorded files
- advance `RENDERING_SCENES` to `GENERATING_SUBTITLES` only after all scene outputs reverify

Public function:

```python
render_or_verify_audio_duration_scenes(db: Session, generation_job_id: str) -> None
```

The renderer's existing Manim `low_quality` profile is a temporary implementation choice for intermediate clips only; it does not freeze final-output quality settings. Paths, media gate, duration tolerance, state flow, and crash limitations are canonical in `DATA_CONTRACTS.md` Section 20.1. This module does not generate subtitles, synchronize audio/video, assemble the final MP4, or complete a job.

---

36. Subtitle Generator

File

backend/video/subtitle_generator.py

Responsibilities:

- create SRT subtitles
- use actual narration duration
- produce scene subtitle file
- validate cue structure, order, timestamp bounds, and non-empty text
- publish without replacing an existing file

Public function:

generate_subtitles(
    scene_id: str,
    narration: str,
    duration: float,
    output_path: str
) -> str

Returns subtitle path.

Subtitle timing is derived from the authoritative actual duration.

The deterministic proportional segmentation and timing policy, SRT path, validation rules, safe publication, and limits are canonical in `DATA_CONTRACTS.md` Section 22. This generator does not claim speech-aligned word timestamps.

### 36.1 Subtitle Stage

File:

`backend/video/subtitle_stage.py`

Public worker-stage operation:

```python
generate_or_verify_scene_subtitles(db: Session, generation_job_id: str) -> None
```

This stage runs only while the job is `GENERATING_SUBTITLES`. It revalidates ordered persisted scenes, their narration, measured/stored audio duration and ownership, and the corresponding rendered VIDEO assets. It reuses only matching, validated SUBTITLE assets or creates missing outputs when the canonical path is absent. It preserves and rejects unrecorded files, records each subtitle asset, verifies the complete set, then advances to `ASSEMBLING`. It does not synchronize, assemble, validate a final MP4, or mark a job completed. Shared SRT/path/checkpoint rules are defined only in `DATA_CONTRACTS.md` Section 22.

---

37. Synchronizer

File

backend/video/synchronizer.py

Responsibilities:

- freshly probe/decode and verify the already-persisted silent scene VIDEO, AUDIO WAV, and SUBTITLE SRT pairing
- enforce the duration and cue-bound rules in `DATA_CONTRACTS.md` Section 21
- return the existing project-relative asset paths and measured audio duration without creating or modifying files

Public function:

synchronize_scene(
    scene: dict,
    audio_info: dict,
    video_path: str,
    subtitle_path: str
) -> dict

Synchronization must not use Gemini's "target_duration" as the authoritative runtime duration.

`audio_info` contains exactly `audio_path` and freshly probed `measured_duration`. The synchronizer verifies file/media structure and timing; the database orchestration stage verifies asset ownership, plan association, sequence order, and persisted metadata. It rejects any missing, corrupt, unreadable, out-of-bounds, or out-of-tolerance input. The frame-based audio/video tolerance and SRT bounds are canonical in `DATA_CONTRACTS.md` Section 21; no speech-word alignment is claimed.

### 37.1 Synchronization Checkpoint Stage

File: `backend/video/synchronization_stage.py`

```python
synchronize_or_verify_video_job(db: Session, generation_job_id: str) -> None
```

Runs while the job is `ASSEMBLING`. It validates exactly one correctly owned AUDIO, rendered VIDEO, and SUBTITLE asset for every ordered plan scene; verifies paths, media contents and duration metadata; computes the contiguous logical timeline from freshly measured audio durations; then sets all scene rows to `SYNCHRONIZED` in one database transaction. It does not create or mutate media files, add assets, or change the job status. A complete set of recorded assets is required; unrecorded files are preserved and rejected. A repeated invocation re-verifies the pairing safely. Detailed shared rules are only in `DATA_CONTRACTS.md` Section 21.

`ASSEMBLING` covers synchronization verification/checkpoint and the later FFmpeg assembly. `VideoScene.status = SYNCHRONIZED` records completion of the former per-scene checkpoint; it does not mean a final MP4 exists. The video API schedules this worker after job commit through FastAPI `BackgroundTasks`.

---

38. FFmpeg Assembler

File

backend/video/ffmpeg_assembler.py

Responsibilities:

- validate fresh media/timeline inputs and preserve ordered scene/audio pairing
- burn the per-scene SRT subtitles into the final picture
- normalize/concatenate streams to the approved final encoding profile
- produce and inspect a staged final MP4 without overwriting an existing path

Public function:

assemble_video(
    scene_inputs: list[dict],
    output_path: str
) -> str

FFmpeg is mandatory. `scene_inputs` are the exact ordered successful synchronization results in `DATA_CONTRACTS.md` Section 21. This module validates media and SRT timing but does not validate database ownership; `assembly_stage.py` does that before calling this function. The frozen subtitle mode is burned-in subtitles, while the original SRT remains a separate asset. The approved MP4 profile is H.264 1280×720 at 30 FPS, `yuv420p`, AAC 48 kHz stereo. Prefer `libx264` with `veryfast`/CRF 23; use Windows `h264_mf` at 4 Mbit/s only when `libx264` is unavailable. AAC and the subtitles filter are required.

`output_path` must be a previously absent staging MP4 under generated media. The function rejects any existing path, checks FFmpeg exit and nonempty output, probes the required stream/profile and derived timeline bounds, fully decodes the result, and returns the staged path. These are assembly-integrity checks; the final validation gate remains separate. `DATA_CONTRACTS.md` Section 24 is the sole shared contract source.

### 38.1 Final-video assembly stage

File: `backend/video/assembly_stage.py`

Public function:

```python
assemble_or_verify_video_job(db: Session, generation_job_id: str) -> None
```

Runs only in `ASSEMBLING` after synchronization. It verifies every scene is `SYNCHRONIZED` and every AUDIO, rendered VIDEO, and SUBTITLE asset matches the current job, plan, scene, path, and file size. It uses a lesson-scoped local lock because the canonical final path is lesson-scoped. It publishes only to the existing `final_video.mp4` path without replacement and persists a `FINAL_VIDEO` asset with the current `video_plan_id` and `scene_id = NULL`. A matching recorded output is freshly verified and reused. Unrecorded paths, other-plan records, duplicates, or inconsistent outputs fail without deleting or adopting files. File publication and the asset-row transaction are not atomic; an orphan after a crash or persistence failure requires manual recovery. Success leaves the job in `ASSEMBLING`; this stage never marks it `COMPLETED`.

---

### 38.2 Final-video validation stage

File: `backend/video/final_validation_stage.py`

Public function:

```python
validate_and_complete_video_job(db: Session, generation_job_id: str) -> None
```

Runs only for an `ASSEMBLING` job after synchronization and assembly. It reuses `assembly_stage.final_video_validation_context` for the exact plan-owned FINAL_VIDEO and ordered synchronized inputs, then calls `verify_assembled_video` for fresh source-media, subtitle-bound, final-profile, timeline, and complete-decode checks. The validator requires exactly one FINAL_VIDEO asset with matching job student/lesson/current plan, NULL scene, canonical path, and current file size. It does not infer burned-in subtitle visibility from the SRT record; that needs visual review. Only after verification does it compare-and-set the same plan's job from ASSEMBLING to COMPLETED and commit 100% progress plus completion time. Validation or commit errors return no completion result and use the worker's safe FAILED path. Re-entry for an already COMPLETED job is idempotent. It creates no files, asset records, statuses, schema fields, or migrations.

---

39. Assessment Question Generator

File

backend/assessment/question_generator.py

Responsibilities:

- generate assessment questions
- map each question to exactly one concept
- validate question structure

Public function:

generate_assessment_questions(
    lesson: dict,
    concepts: list[dict]
) -> list[dict]

Each question MUST contain exactly one authoritative "concept_id".

The provider proposes `concept_name`, never canonical IDs. Python maps the normalized name to exactly one canonical concept already associated with the resolved lesson and assigns `concept_id`. Student-owned lessons use persisted lesson content, level, and mappings. Global lessons require an explicit level and a matching curated content entry; their validated concepts are reconciled into canonical concepts and lesson mappings in the assessment-creation transaction, without changing the structural Lesson row or overwriting existing Concept attributes. See `DATA_CONTRACTS.md` for canonical input and question shapes.

V1 assessment generation produces exactly 5 questions unless "DATA_CONTRACTS.md" is explicitly changed before implementation.

Each provider proposal identifies its concept using `concept_name`; it never emits canonical IDs or ownership fields. Python validates the proposal and the service resolves concept names, assigns IDs, and persists the question set. The serialized field `difficulty` is set by Python from the resolved source lesson level.

---

40. Assessment Evaluator

File

backend/assessment/evaluator.py

Responsibilities:

- evaluate submitted answers
- calculate question scores
- generate concept evidence
- calculate total score
- calculate percentage

Public function:

evaluate_attempt(
    assessment: dict,
    answers: list[dict]
) -> dict

Concept evidence is assigned to the question's single "concept_id".

No multi-concept evidence splitting exists in V1.

This implementation milestone uses deterministic grading: trim/collapse whitespace and case-insensitive comparison for text; trim-only and case-sensitive comparison for `CODE_OUTPUT`; full marks for correct and zero for incorrect. Require exactly one nonblank answer for each question. Gemini is not used to grade results.

---

41. Assessment Service

File

backend/services/assessment_service.py

Responsibilities:

- create assessments
- retrieve assessments
- create attempts
- evaluate submissions
- persist answers
- update attempt status
- update assessment status
- create assessment-attempt history events
- create assessment history events

Public functions:

create_assessment(
    db: Session,
    lesson_id: str,
    student_id: str,
    level: int | None = None
) -> Assessment

get_assessment(
    db: Session,
    student_id: str,
    assessment_id: str
) -> dict

create_attempt(
    db: Session,
    student_id: str,
    assessment_id: str
) -> AssessmentAttempt

submit_attempt(
    db: Session,
    student_id: str,
    attempt_id: str,
    answers: list[dict]
) -> dict

get_attempt(
    db: Session,
    student_id: str,
    attempt_id: str
) -> dict

get_assessment_history(
    db: Session,
    student_id: str
) -> list

Assessment lifecycle:

READY
 ↓
attempt created
 ↓
attempt IN_PROGRESS
 ↓
submission
 ↓
attempt COMPLETED

Multiple attempts are preserved.

`POST /lessons/{lesson_id}/assessment` reuses the existing assessment for the same student/lesson pair. For global lessons `level` is mandatory and resolves the version-controlled curated content; Python creates/reuses canonical concept records and lesson mappings in the same assessment transaction, preserving existing concept attributes and leaving the structural Lesson row unchanged. For student lessons, persisted `lesson_json`, level, and mappings are authoritative. `POST /assessments/{assessment_id}/attempts` returns an existing `IN_PROGRESS` attempt to support safe resume; otherwise it creates the next attempt number. Submission requires all five unique answers and commits answer rows, totals, statuses, and history as one transaction. Exact scoring rules are canonical in `DATA_CONTRACTS.md`.

Because `Assessment` has no separate level column, a global assessment's five question `difficulty` values record its source level. Reuse requires exactly five questions whose difficulty all matches the newly requested explicit level; otherwise return `409 ASSESSMENT_LEVEL_CONFLICT` without regenerating or changing persisted questions.

An assessment status becomes `COMPLETED` after at least one completed attempt; it remains available for further separately numbered attempts. The submit transaction persists all answers, result totals, assessment/attempt status, completion history, concept Knowledge updates, and `KNOWLEDGE_UPDATED` history events atomically. It uses persisted question concept IDs and `evaluate_attempt`; the attempt-status recheck under `BEGIN IMMEDIATE` prevents duplicate evidence application. Recommendations remain separate.

---

42. Concept Graph

File

backend/knowledge/concept_graph.py

Responsibilities:

- retrieve concept relationships
- traverse prerequisite relationships
- identify missing prerequisites

Public functions:

get_prerequisites(
    db: Session,
    concept_id: str
) -> list

find_missing_prerequisites(
    db: Session,
    student_id: str,
    concept_id: str
) -> list

Prerequisite relationships:

PREREQUISITE_OF
REQUIRES

A prerequisite is considered missing when mastery is below:

0.50

Prerequisites recommend or warn.

They do not hard-lock lessons.

---

43. Mastery Engine

File

backend/knowledge/mastery_engine.py

Responsibilities:

- calculate mastery
- calculate mastery status
- calculate confidence
- apply assessment evidence

Public functions:

calculate_mastery(
    old_mastery: float,
    evidence: float
) -> float

get_mastery_status(
    mastery_score: float
) -> str

Mastery formula:

new_mastery =
    old_mastery * 0.4 +
    evidence * 0.6

Confidence:

confidence =
    min(1.0, total_concept_assessment_observations / 5.0)

The cumulative observation count is `Knowledge.attempt_count` after adding the current evidence's `observation_count`.

Only evaluated assessment evidence changes mastery.

Watching a video does not increase mastery.

---

44. Recommendation Engine

File

backend/knowledge/recommendation_engine.py

Responsibilities:

- detect weak concepts
- identify missing prerequisites
- determine recommendation type
- determine recommendation priority
- return stable, deduplicated candidates without database writes

Public function:

generate_recommendations(
    db: Session,
    student_id: str
) -> list

Candidates use the existing persisted Knowledge, assessment attempts, prerequisite relationships, lesson-concept mappings, and accessible owned/shared paths. A candidate must reference real accessible records and include a reason derived from that evidence. `get_dashboard_path_rows(db, student_id)` returns the ordered path/course/item/lesson tuples used by dashboard and recommendation calculations. Shared access is limited to active predefined paths; private paths and lessons must be owned by the student. V1 has no enrollment table.

Recommendation types:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

Statuses:

PENDING
COMPLETED

Priority:

1 = highest
5 = lowest

No duplicate pending recommendation may exist for the same:

student_id
recommendation_type
concept_id
lesson_id

---

45. Knowledge Service

File

backend/services/knowledge_service.py

Responsibilities:

- persist assessment evidence
- update student knowledge
- calculate mastery using the mastery engine
- update confidence
- retrieve knowledge

Public functions:

update_knowledge_from_evidence(
    db: Session,
    student_id: str,
    concept_id: str,
    evidence_score: float,
    observation_count: int,
    correct_count: int,
    source: str
) -> Knowledge

`observation_count` and `correct_count` are added to the existing cumulative knowledge counts. Confidence is calculated from cumulative `attempt_count` after applying the observation increment.

get_student_knowledge(
    db: Session,
    student_id: str
) -> list

get_student_knowledge_graph(db: Session, student_id: str) -> dict

Python controls:

- mastery
- confidence
- status
- attempt count
- correct count

Gemini does not control these values.

`backend/api/knowledge.py` exposes authenticated `GET /students/{student_id}/knowledge`, `/knowledge/weak`, and `/knowledge/graph`. `GET /knowledge/graph` is read-only and includes global lessons plus the current student's own lessons, their persisted mappings, and graph edges only when both endpoints are accessible. It never creates missing records. `DATA_CONTRACTS.md` defines the node/edge shape and the graph-only `NO_EVIDENCE` presentation value.

---

46. Recommendation Service

File

backend/services/recommendation_service.py

Responsibilities:

- persist recommendations
- retrieve recommendations
- complete recommendations

Public functions:

get_student_recommendations(
    db: Session,
    student_id: str
) -> dict

complete_recommendation(
    db: Session,
    student_id: str,
    recommendation_id: str
) -> dict

The service validates identifiers, owns the SQLite transaction, persists new justified recommendation rows with `RECOMMENDATION_CREATED` history events atomically, deduplicates pending candidate keys, and returns pending records with joined display labels. Completion verifies ownership, changes the recommendation status/timestamp, and appends `RECOMMENDATION_COMPLETED` in one transaction. Recommendation operations do not change progress or mastery. The GET reconciliation is the documented read side effect; no generation endpoint or Gemini call is used.

---

47. Progress Service

File

backend/services/progress_service.py

Responsibilities:

- create lesson progress when required
- update lesson progress
- calculate lesson progress state

Public functions:

get_lesson_progress(
    db: Session,
    student_id: str,
    lesson_id: str
) -> dict

update_lesson_progress(
    db: Session,
    student_id: str,
    lesson_id: str,
    progress_data: dict
) -> dict

get_student_progress(db: Session, student_id: str) -> dict

Progress status:

NOT_STARTED
IN_PROGRESS
COMPLETED

Progress percentage:

0–100

The response rules and persisted-evidence criteria are canonical in DATA_CONTRACTS.md Section 33. A completed assessment attempt marks a lesson complete; a completed video is optional progress and does not update knowledge mastery. A browser playback-ended signal can be persisted only when a COMPLETED job exists. Submitted status/percentage values never override server calculations.

---

48. Dashboard Service

File

backend/services/dashboard_service.py

Responsibilities:

- collect authoritative student state
- build dashboard response

Public function:

get_student_dashboard(
    db: Session,
    student_id: str
) -> dict

Dashboard information may include:

- overall progress
- current course
- current lesson
- course progress
- strong concepts
- developing concepts
- weak concepts
- recent lessons
- assessment results
- knowledge overview
- recommendations
- learning history summary

The dashboard does not create independent knowledge calculations.

The service reuses the Progress and History services. It reports active shared curriculum and student-owned paths as available, never enrolled. Per-path/course percentages use required path-item rows and completed assessment-attempt evidence; top-level progress retains the Progress Service denominator. Dashboard reads may invoke recommendation reconciliation, which persists only justified recommendation/history rows. No schema migration is required.

---

49. Video Service

File

backend/services/video_service.py

Responsibilities:

- allow a global lesson or verify student-owned lesson ownership
- verify lesson exists
- resolve and validate lesson content and effective level before job creation
- enforce one-active-job rule
- create generation job
- retrieve video status
- retrieve video plan
- retrieve final video information

Public functions:

create_video_generation_job(
    db: Session,
    student_id: str,
    lesson_id: str,
    requested_level: int | None = None
) -> GenerationJob

The current job-status lookup is implemented as:

get_owned_generation_job(
    db: Session,
    student_id: str,
    generation_job_id: str
) -> GenerationJob

resolve_video_job_input(
    db: Session,
    generation_job_id: str
) -> ResolvedVideoInput

The initial end-to-end video-generation request creates:

GenerationJob
job_type = VIDEO
status = QUEUED
video_plan_id = NULL

When the complete rendering pipeline is available, the actual video plan is created by its generation job during:

PLANNING

The active-job scope is `(student_id, lesson_id)`, not lesson alone. Before creating a job, the service must serialize the active-job lookup and insert in a SQLite write transaction (for example, acquire a write lock before checking); a check-then-create query is not concurrency-safe. No schema constraint is currently available to enforce this invariant. Plan retrieval is also scoped by the authenticated student, including for a global lesson.

Global lesson planning resolves the explicitly requested level and validated content from the version-controlled `data/global_lesson_content.json` source as defined in `DATA_CONTRACTS.md`. Student-generated lesson planning uses the stored `lesson_json` and `level`; a conflicting requested level is rejected. Resolve and validate all input before creating a generation job. Missing/invalid request level uses `INVALID_INPUT`; missing, ambiguous, or invalid configured lesson content uses `VIDEO_INPUT_UNAVAILABLE`. Planning remains internal until the complete rendering pipeline exists, may persist a validated plan, and must not expose a planning-only job as completed. The bounded worker invocation normally continues across committed checkpoints to terminal success/failure. It exits without changing status if ownership or a database read cannot be established; a readable owned no-progress checkpoint is failed safely. A plan-less stale `PLANNING` claim is requeued once only after exclusive per-job OS-lock acquisition proves its prior owner is no longer live, and `GenerationJob.planning_recovery_count` is atomically incremented with that transition; missing owner-sidecar metadata cannot reset this durable limit and corrupt metadata fails recovery closed. The API dispatches new jobs; duplicate POSTs retain the 409 response and may re-dispatch any active job. A live owner makes that dispatch a bounded no-op; Windows contenders wait at most three seconds. BackgroundTasks is not durable and there is no automatic scheduler or retry after `FAILED`.

After successful planning:

video_plan_id = VPL_000001

The video service does not itself render Manim or run FFmpeg.

The video API validates/resolves input before writes, serializes active-job lookup and insertion with SQLite `BEGIN IMMEDIATE`, commits one `QUEUED` job, then registers the worker with FastAPI `BackgroundTasks`. Duplicate POSTs still return 409 and may re-dispatch any active job; a live worker lock makes duplicate dispatch a bounded no-op. The service does not call Gemini, Manim, TTS, subtitles, or FFmpeg.

The job-creation function persists the request's explicit level in `GenerationJob.requested_level`. The worker-input resolver loads the VIDEO job by ID, uses its stored student and lesson IDs for authorization, and reuses `resolve_video_request`: global lessons require persisted `requested_level`; student-generated lessons use the stored lesson level and reject a conflicting non-NULL job value. It returns validated content, effective level, curated content version, and optional notes from that same authorized student-owned lesson without calling the planner or renderer.

---

50. Generation Job

File

backend/jobs/generation_job.py

Implemented planning, preview, and audio-stage worker responsibilities:

- claim only a persisted `QUEUED` video job and commit `PLANNING` before provider work
- recover validated content, effective level, and content version from persisted job/lesson data
- call the existing planner, which validates through the canonical scene validator
- atomically persist the validated plan, all scene rows, the job-plan link, and `RENDERING_SCENE_PREVIEWS`
- render ordered silent previews from persisted scene rows at `target_duration`, carrying serialized state between scenes
- probe each clip, persist its `VIDEO` asset association, and set `SCENES_RENDERED` only after all clips verify
- within the same bounded worker invocation, reverify previews, enter `GENERATING_AUDIO`, and generate/reuse plan-scoped TTS files
- persist each audio asset and scene duration/status together, then verify the complete set before advancing to `RENDERING_SCENES`
- on handled failure, roll back the current database transaction and record `FAILED` with a safe code
- reuse valid recorded assets and generate only missing outputs; reject, preserve, and never adopt or overwrite unrecorded files

Worker entry point:

run_video_generation_job(generation_job_id: str) -> None

The worker implements plan/scene persistence, silent previews, narration audio, Step 7F.8 audio-duration scene video, Step 7F.9 subtitles, and Steps 7F.10–7F.12 within `ASSEMBLING`. It uses persisted records and does not regenerate a plan for a job already in a later stage. After `SCENES_RENDERED`, the same bounded invocation re-verifies the preview checkpoint, sets `GENERATING_AUDIO`, and runs the audio stage. That status remains while audio is generated and while persisted files are checked; it is not a completion signal. Only a complete verified set advances to `RENDERING_SCENES`. The invocation continues by rendering scene clips with verified persisted `actual_duration` and serialized carry state; only the complete persisted scene-video set advances to `GENERATING_SUBTITLES`. It then generates or safely reuses proportional SRT files from persisted scene narration and verified audio duration; only the complete verified subtitle set advances to `ASSEMBLING`. At `ASSEMBLING`, the worker first re-verifies separate VIDEO/AUDIO/SUBTITLE assets and commits every scene as `SYNCHRONIZED`, then assembles or safely reuses the matching lesson-level FINAL_VIDEO asset, then runs the fresh final-validation gate. Only successful final validation and its status commit advance the job to `COMPLETED`. Preview clips use `target_duration` and remain separate from later outputs. A process interruption can leave an active checkpoint. A plan-less stale `PLANNING` claim can be requeued once after the exclusive job lock proves the prior worker is gone; `GenerationJob.planning_recovery_count` is atomically incremented and remains authoritative when sidecar metadata is missing or the lock directory is deleted, while corrupt metadata fails closed. Other supported checkpoints can be resumed by a later invocation. Handled failures transition to `FAILED`, with no automatic retry or durable scheduler. The API schedules new jobs and may re-dispatch any active job with the existing 409 response. A per-job local thread/file lock serializes workers; a live-owner duplicate is a bounded no-op, and Windows contention waits at most three seconds.

For plan-less `PLANNING` recovery, `GenerationJob.planning_recovery_count` is the durable one-time limit. The SQLite compatibility upgrade adds the field with `NOT NULL DEFAULT 0` and a CHECK allowing only 0 or 1; the lifecycle table rebuild carries it forward with existing rows. Recovery increments the count atomically with the `PLANNING` → `QUEUED` compare-and-set after exclusive per-job locking proves the prior cooperating worker is no longer live. Missing owner-sidecar metadata or deletion of the lock directory cannot reset the database count; corrupt owner metadata fails closed. An intact pre-migration sidecar count is honored at rollout, but a count already lost before migration is unrecoverable. A second recovery is recorded as the existing safe job failure. No age-based takeover or automatic retry of `FAILED` jobs is introduced.

The currently implemented transaction-owned primitives are:

- `claim_generation_job(db, generation_job_id)` — compare-and-set `QUEUED` to `PLANNING`;
- `update_generation_job_status(db, generation_job_id, status, progress_percent)` — advance through the documented processing stages in order;
- `fail_generation_job(db, generation_job_id, error_code)` — persist `FAILED` and a canonical safe error code.

The lifecycle primitives do not commit independently; the worker owns commit/rollback. `update_generation_job_status` rejects `COMPLETED`; only the final-validation stage may perform the compare-and-set completion after fresh media verification. Preview continuation is possible only from the persisted active preview stage; retries after `FAILED` and automatic resume scheduling are not implemented.

The schema compatibility upgrades add nullable `generation_jobs.requested_level` with a 1/2/3 CHECK and `generation_jobs.planning_recovery_count` with `NOT NULL DEFAULT 0` and a 0/1 CHECK. The recovery counter is added in place for existing SQLite databases before the lifecycle-status rebuild; the rebuild preserves rows, IDs, columns, constraints, indexes, defaults, and foreign keys and is idempotent. Rows already carrying the database field retain its value and legacy rows start at 0. During rollout, an intact legacy owner sidecar count of 1 is honored once; a legacy count whose sidecar was already lost cannot be reconstructed. Thereafter the database counter is authoritative. Existing queued global jobs with NULL cannot be planned and fail safely; student-generated jobs can still use the lesson's stored level.

The worker creates its own SQLAlchemy session through the database layer for each checkpoint step, loads the job, executes and persists its database work, commits or rolls back, and closes the session before continuing. A request-scoped session is never passed to the worker. A session is closed between bounded worker steps; stage functions may share it within a step but roll back or commit before long provider/media work. It commits the QUEUED-to-PLANNING claim before provider work. Plan/scene creation, the job-plan link, and the RENDERING_SCENE_PREVIEWS transition share one transaction. Preview outputs are probed before VIDEO asset rows are committed; VideoScene.status remains VALIDATED. Only after every preview pair verifies does the worker commit SCENES_RENDERED. In the same bounded invocation, it re-verifies previews and enters GENERATING_AUDIO. The audio stage uses Windows SAPI through `tts_engine.generate_audio`, stores each WAV at the plan-scoped path in DATA_CONTRACTS.md, verifies file and duration, and commits its AUDIO GeneratedAsset with VideoScene.actual_duration and AUDIO_GENERATED in one transaction. After all planned scenes have exactly one correctly owned/located asset, a readable positive-duration WAV, and a measured duration matching the persisted scene duration within the canonical tolerance, it advances to RENDERING_SCENES. The invocation continues with Step 7F.8, revalidates audio, renders scenes using verified persisted durations with serialized continuity, and commits each VIDEO asset with `VideoScene.status = RENDERED`; it advances to GENERATING_SUBTITLES only after the full output set verifies. It then runs Step 7F.9, verifies the same-plan audio/video inputs, generates or reuses one deterministic SRT per scene, commits each SUBTITLE asset, re-verifies the complete set, and advances to ASSEMBLING. At ASSEMBLING, Step 7F.10 verifies each ordered media pairing and commits all scene rows as SYNCHRONIZED. Step 7F.11 then consumes that verified set, burns subtitles into the 1280×720/30 FPS H.264/AAC MP4, safely publishes the lesson-level final file, and records a plan-owned FINAL_VIDEO asset. Step 7F.12 rechecks this recorded asset against the current plan and every synchronized source, runs the canonical FFprobe/profile/duration/decode gate, then compare-and-sets the job to COMPLETED. The job's plan owns asset job association because GeneratedAsset has no generation_job_id field; no schema change is introduced. Per-job and per-lesson local locks serialize stage work. Expected-path files without matching asset records are preserved and rejected; published files are never silently adopted, overwritten, or deleted. A hard interruption can leave a stage active; a plan-less stale PLANNING claim can be requeued once only after exclusive lock acquisition proves the prior owner is gone. Other supported active checkpoints can be resumed by a later invocation. Handled failures are FAILED and are not automatically retried. Duplicate POSTs retain 409 and may re-dispatch any active job; a live-owner lock makes duplicate dispatch a no-op. Windows worker-lock contention waits at most three seconds. There is no durable scheduler.

Preview-stage service interface:

```python
render_or_verify_scene_previews(db: Session, generation_job_id: str) -> None
```

It owns preview file locking, persisted-plan/scene consistency checks, output probing and asset persistence, and the guarded transition to SCENES_RENDERED. It does not generate a plan, call Gemini, generate audio, or mark a scene RENDERED.

Any fatal failure:

FAILED

On failure:

error_message

is persisted.

If failure occurs before a video plan is created:

video_plan_id = NULL

If failure occurs after planning:

video_plan_id = existing VPL ID

Persist a validated plan and all its scene rows in one database transaction. If validation or that transaction fails, no partial plan/scene rows remain; the job is marked `FAILED` in a separate transaction and retains a safe diagnostic. When a process is interrupted during `RENDERING_SCENE_PREVIEWS`, an explicit worker invocation may reuse verified recorded assets and render missing previews; it must not regenerate or overwrite the persisted plan or verified previews. An unrecorded output file is preserved and causes a safe failure because its provenance cannot be proven from its path or media properties. A plan-less `PLANNING` interruption may be reset to `QUEUED` once only after exclusive lock acquisition proves the previous worker is no longer live. Duplicate POSTs may re-dispatch any active checkpoint while preserving the 409 contract. Lock/status errors without established ownership preserve the job row. There is no automatic scheduler or retry after `FAILED`. No `PLAN_READY` status is introduced. `COMPLETED` remains reserved for a validated final MP4.

The job owns the authoritative state transitions.

---

51. ID Utility

File

backend/utils/ids.py

Responsibilities:

- generate canonical IDs

Public functions:

generate_student_id() -> str
generate_course_id() -> str
generate_learning_path_id() -> str
generate_learning_path_item_id() -> str
generate_lesson_id() -> str
generate_concept_id() -> str
generate_relationship_id() -> str
generate_knowledge_id() -> str
generate_progress_id() -> str
generate_video_plan_id() -> str
generate_video_scene_id() -> str
generate_generation_job_id() -> str
generate_asset_id() -> str
generate_assessment_id() -> str
generate_question_id() -> str
generate_attempt_id() -> str
generate_answer_id() -> str
generate_recommendation_id() -> str
generate_history_id() -> str

ID format:

PREFIX_000001
PREFIX_000002
PREFIX_000003
...

Prefixes:

STU
CRS
LP
LPI
LES
CON
REL
KNO
PRG
VPL
SCN
JOB
AST
ASM
QUE
ATT
ANS
REC
HIS

IDs are generated by Python.

Each entity type has its own sequential six-digit counter.

IDs must be unique within their entity table.

---

52. File Utility

File

backend/utils/files.py

Responsibilities:

- canonical generated paths
- directory creation
- file existence checks
- file-size retrieval
- project-relative path handling

Generated assets use:

generated/students/{student_id}/lessons/{lesson_id}/

Lesson files:

input.json
lesson.json
video_plan.json

Scene files:

scenes/
  scene_000001/
    scene_000001.mp4
    scene_000001.wav
    scene_000001.srt

Final output:

final_video.mp4

Absolute filesystem paths are never returned by API responses.

---

53. JSON Utility

File

backend/utils/json_utils.py

Responsibilities:

- JSON serialization
- JSON deserialization
- safe JSON persistence
- validation of JSON-compatible structures

Public implementation may contain internal helpers, but no business logic.

---

54. Validators

File

backend/utils/validators.py

Responsibilities:

- shared validation helpers
- numeric range validation
- identifier validation
- required-field validation
- status validation
- common contract validation

Validators do not perform database persistence.

---

55. Main Application

File

backend/main.py

Responsibilities:

- create FastAPI application
- configure middleware
- configure signed session middleware
- initialize database
- register routers
- configure startup/shutdown

Session:

wh_session

Session configuration must follow "ARCHITECTURE.md".

"main.py" contains no educational business logic.

---

56. Dependency Direction

Allowed architecture:

API
 ↓
Services
 ↓
Repositories
 ↓
Database

Services may additionally call their designated domain engines:

Services
 ├── AI
 ├── Knowledge
 ├── Video
 └── Assessment

AI modules:

AI → Gemini SDK / configuration / schemas / utilities

Video modules:

Video → Manim / TTS / FFmpeg / utilities

Knowledge modules:

Knowledge → repositories / database models / utilities

Database modules:

Database → SQLAlchemy only

Strict prohibitions:

AI → API                 FORBIDDEN
AI → services            FORBIDDEN

Video → API              FORBIDDEN
Video → API routers      FORBIDDEN

Database → services      FORBIDDEN
Database → API           FORBIDDEN

Repositories → Gemini   FORBIDDEN
Repositories → Manim    FORBIDDEN
Repositories → FFmpeg   FORBIDDEN

Routers remain thin.

---

57. Generic Video Rule

The renderer operates exclusively from the generic scene contract.

No topic-specific renderer branches are permitted.

Forbidden:

if topic == "binary_search":
    ...

The existing:

threads_json_video.py

is not imported.

It is not a dependency.

It is only a visual-quality reference for:

- diagram-first teaching
- object continuity
- highlighting
- arrows
- state transitions
- work-video presentation style

The V1 implementation must be generic.

---

58. Video Timing Rule

Gemini provides:

target_duration

This is a target only.

Actual TTS duration is authoritative.

Example:

target_duration = 6.0
actual TTS duration = 7.4

The authoritative runtime duration becomes:

7.4 seconds

The synchronizer, subtitles, and final assembly must use the actual timeline.

---

59. Assessment → Knowledge Rule

Every assessment question has exactly one:

concept_id

Therefore:

question
   ↓
one concept
   ↓
earned marks
   ↓
evidence score
   ↓
knowledge update

V1 does not split one question's evidence across multiple concepts.

---

60. Learning History Rule

Important events are persisted in "learning_history".

Examples:

LESSON_CREATED
LESSON_COMPLETED
VIDEO_STARTED
VIDEO_COMPLETED
ASSESSMENT_STARTED
ASSESSMENT_ATTEMPT_COMPLETED
KNOWLEDGE_UPDATED
RECOMMENDATION_CREATED
RECOMMENDATION_COMPLETED

History is append-only.

It does not replace authoritative current-state tables.

---

61. Transaction and Session Rule

API requests obtain a database session through the database layer.

Background video generation must use its own database session.

The background job must not reuse the request's database session.

Services control transaction boundaries.

A failed transaction must not leave partially committed state that violates the database contract.

---

62. Error Rule

Errors are represented through the standard API error contract.

Important known error:

ACTIVE_VIDEO_JOB_EXISTS

Other error codes must come from the established API/data contracts.

Modules must not invent incompatible error response structures.

---

63. Module Freeze

A module may not:

- introduce a new database table
- introduce a new persistent entity
- introduce a new API route
- change a contract
- introduce a new status
- introduce a new visual primitive
- change an ID prefix
- change ID format
- change database field names
- change JSON field names
- change filesystem paths
- change ownership rules
- change authentication architecture

without first updating the appropriate source-of-truth document.

Any such change requires reconciliation across all affected documents before coding continues.

---

64. Implementation Completeness Test

Before coding begins, the following question must have a YES answer:

«If every Python file in WH were deleted, could a competent developer reconstruct the backend structure, interfaces, database interactions, API behavior, AI boundaries, video pipeline, assessment flow, knowledge flow, and filesystem behavior from the seven source-of-truth documents without making an architectural decision?»

If the answer is NO, the architecture is not frozen.

The seven documents must therefore remain mutually consistent before implementation begins.
