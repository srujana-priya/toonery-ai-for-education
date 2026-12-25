WH — System Architecture

1. Purpose

WH is a local AI-powered educational tutor that:

1. accepts a student's learning request,
2. generates a structured lesson using Groq first, with eligible Gemini fallback,
3. converts the lesson into a generic visual teaching plan,
4. renders visual scenes using Manim,
5. generates narration using TTS,
6. generates subtitles,
7. synchronizes the scene to actual audio duration,
8. assembles scenes using FFmpeg,
9. generates an assessment,
10. evaluates student performance,
11. updates concept-level knowledge,
12. recommends what the student should learn next.

V1 is designed for a local college/demo environment while keeping the architecture expandable.

The supported Windows local-development commands and runtime dependency groups
are documented in [LOCAL_DEVELOPMENT_SETUP.md](LOCAL_DEVELOPMENT_SETUP.md).
Uvicorn serves the existing FastAPI application. The app imports its registered
video worker and Manim renderer at construction time, so the current application
requirements include Manim; Uvicorn startup itself does not render media. The
lifespan initializes the configured database and missing curriculum records, so
startup checks that must preserve local data use temporary database/output paths.

---

2. V1 Technology Stack

Layer| Technology
Frontend| React
Backend| FastAPI
ASGI server| Uvicorn
Database| SQLite
ORM| SQLAlchemy
AI| Groq primary with eligible Gemini fallback
Authentication| Starlette signed session cookie
Session cookie| "wh_session"
Password hashing| PBKDF2-HMAC-SHA256
TTS| pyttsx3 / Windows SAPI
Animation| Manim
Video assembly| FFmpeg
Media storage| Local filesystem
Background execution| FastAPI BackgroundTasks

V1 does NOT use:

- JWT
- Redis
- Celery
- PostgreSQL
- Neo4j
- Kubernetes
- cloud workers
- vector databases
- distributed queues

---

3. High-Level Architecture

USER
  |
  v
REACT FRONTEND
  |
  v
FASTAPI API
  |
  +----------------------+
  |                      |
  v                      v
AUTH / SESSION       APPLICATION SERVICES
                         |
             +-----------+-----------+
             |           |           |
             v           v           v
          SQLite      Gemini/Groq  FILESYSTEM
             |           |           |
             |           |           |
             v           v           v
        Structured   Educational   Generated
           State     Intelligence    Assets
                         |
                         v
                  LESSON JSON
                         |
                         v
                  VIDEO PLANNER
                         |
                         v
                  VIDEO PLAN JSON
                         |
                         v
                 SCENE VALIDATION
                         |
                         v
                 SCENE GENERATION
                    /     |      \
                   /      |       \
                 TTS     MANIM   SUBTITLES
                   \      |       /
                    \     |      /
                     v    v     v
                  ACTUAL SCENE
                    DURATION
                       |
                       v
                  SYNCHRONIZER
                       |
                       v
                    FFMPEG
                       |
                       v
                   FINAL MP4
                       |
                       v
                   ASSESSMENT
                       |
                       v
                  EVALUATION
                       |
                       v
               CONCEPT EVIDENCE
                       |
                       v
                KNOWLEDGE UPDATE
                       |
                       v
                RECOMMENDATION
                       |
                       v
                   DASHBOARD

---

4. Architectural Ownership

React

Responsible for:

- displaying UI,
- collecting user input,
- sending API requests,
- displaying API responses,
- displaying lesson/video/assessment/progress state.

React does NOT:

- call Gemini directly,
- calculate mastery,
- generate video,
- access SQLite,
- decide recommendations.

---

FastAPI

Responsible for:

- HTTP interface,
- authentication/session handling,
- request validation,
- response formatting,
- calling application services.

API routers remain thin.

---

Services

Services contain application orchestration and business rules.

Examples:

- "lesson_service.py"
- "video_service.py"
- "assessment_service.py"
- "knowledge_service.py"
- "recommendation_service.py"
- "progress_service.py"
- "dashboard_service.py"

Services may call repositories, AI modules, video modules, and domain engines.

---

SQLAlchemy

Responsible for:

- database models,
- database queries,
- transactions,
- persistence.

---

SQLite

Stores structured application state.

SQLite is the source of truth for:

- students,
- courses,
- learning paths,
- lessons,
- concepts,
- knowledge,
- progress,
- video plans,
- video scenes,
- generation jobs,
- assessments,
- attempts,
- answers,
- recommendations,
- learning history.

Progress is a read-only projection of accessible curriculum/student lessons, completed assessment attempts, completed video jobs, and persisted playback-ended progress events. Lesson completion requires a completed assessment attempt; video completion is reported separately and does not imply mastery. General learning history reads only the authenticated student's append-only `learning_history` events and paginates them; it never creates events.

---

Filesystem

Stores heavy generated assets.

The filesystem is NOT the source of truth for application state.

Database records identify the files.

---

5. Gemini Ownership

Gemini is the educational intelligence layer.

Gemini may:

- generate lesson explanations,
- generate examples,
- identify concepts,
- generate visual requirements,
- create video plans,
- generate assessment questions,
- evaluate semantic short answers,
- generate remedial explanations,
- suggest educational relationships.

Gemini may NOT:

- write directly to SQLite,
- modify mastery values,
- modify database statuses,
- generate student IDs,
- generate lesson IDs,
- execute Python,
- execute Manim,
- execute FFmpeg,
- execute shell commands,
- decide authenticated identity,
- bypass validators,
- modify application architecture.

All lesson-provider output is treated as untrusted structured input.

Provider configuration is server-side. `backend/config/settings.py` reads Groq slots `GROQ_API_KEY` through `GROQ_API_KEY_5`, plus Gemini `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, and `GEMINI_API_KEY_3`; values load through the existing environment/project-root `.env` mechanism and are excluded from settings representations and client responses. Lesson generation and assessment question generation retain Groq-primary/Gemini-fallback behavior for eligible failures. Video planning tries Groq first, then its eligible Gemini fallback, then a deterministic WH planner that uses validated lesson text and the same canonical scene validator; the internal planner uses only the current TEXT renderer primitive and makes no provider request. A Groq HTTP 400 with provider code `json_validate_failed` is classified as invalid provider JSON output and permits one Gemini fallback, without retrying that request. Other non-fallback-eligible Groq errors do not trigger Gemini; the deterministic video fallback may still be used when source content is sufficient. Groq uses the existing `httpx` client, configurable model/base URL, JSON-object response mode, and a 20-second timeout. With one distinct key, transient failures permit at most two attempts; with multiple keys, each receives at most one attempt, except the bounded same-key rate-limit behavior documented in `MODULES.md`. Permanent authentication failures are not repeated with the same key; account-wide, rate-limit, model, and invalid-request errors do not trigger key rotation. Retry-After is honored within the one-second retry cap; longer delays stop the request rather than being violated. Error objects retain only bounded, sanitized status/category/provider metadata, safe request IDs, retry timing, and transport classifications; public responses remain safe. Database failures and unrelated application exceptions do not trigger provider fallback. Each task applies its existing canonical validation to output from either provider before persistence or use. Existing API envelopes remain unchanged. This does not multiply quota or guarantee availability. Gemini remains configured for eligible fallback and other existing Gemini-backed responsibilities.

Video-planning failure diagnostics are attached to the planner exception and emitted by the worker as structured internal application logs, and are appended to the configured generated-root diagnostics JSONL by the existing diagnostics writer. They distinguish provider request, JSON parsing, proposal-validation, and internal-plan failures and retain only bounded allowlisted metadata. Proposal-validation events may include safe rule codes, sanitized contract field paths, and numeric scene/operation indexes; validator messages and submitted values are not copied. They are not stored on `GenerationJob` or returned by the status API; `error_message` remains the existing safe code such as `AI_GENERATION_FAILED`. Prompts, lesson content, student notes, credentials, headers, and raw response bodies are excluded.

---

6. Python Ownership

Python controls:

- orchestration,
- validation,
- database writes,
- IDs,
- authentication ownership,
- business rules,
- mastery calculations,
- prerequisite traversal,
- recommendation rules,
- filesystem paths,
- TTS execution,
- Manim execution,
- FFmpeg execution,
- job state transitions.

---

7. Authentication Architecture

V1 uses a signed browser session.

Cookie:

wh_session

Implementation:

Starlette SessionMiddleware

The session contains the authenticated "student_id".

The client MUST NOT be trusted to identify the current student.

For authenticated requests:

Browser
   |
   v
wh_session
   |
   v
FastAPI dependency
   |
   v
authenticated student_id

All student-owned operations use this identity.

A URL such as:

/students/STU_000002/...

must not allow "STU_000001" to access "STU_000002" data.

Ownership is checked before returning or modifying student-owned resources.

---

8. Password Storage

Passwords are never stored directly.

V1 uses:

PBKDF2-HMAC-SHA256

Parameters:

iterations = 600000
salt = 16 random bytes
derived key = 32 bytes

Stored format:

pbkdf2_sha256$600000$<base64_salt>$<base64_hash>

---

9. Learning Architecture

V1 uses predefined course curriculum data.

Example:

Data Structures
|
+-- 1. Introduction to Data Structures
|   +-- What are data structures?
|   +-- Why data structures are needed
|   +-- Basic complexity idea
+-- 2. Arrays: basics, operations, searching, basic complexity
+-- 3. Linked Lists
|   +-- Linked List basics
|   +-- Singly Linked List
|   +-- Doubly Linked List
|   +-- Circular Linked List
|   +-- operations and complexity
+-- 4. Stack: concept, push, pop, peek, array/list implementations, applications
+-- 5. Queue
|   +-- concept, enqueue, dequeue, array/list implementations
|   +-- Circular Queue, Priority Queue, applications
+-- 6. Trees
|   +-- Tree basics, terminology, Binary Tree, representation
+-- 7. Binary Search Tree (BST): concept, search, insertion, deletion, complexity, BST vs Binary Tree
+-- 8. Tree Traversals
|   +-- BFS / Level Order Traversal
|   +-- DFS: Inorder, Preorder, Postorder
|   +-- Recursive vs iterative traversal
+-- 9. AVL Tree: balanced-tree motivation, balance factor, LL/RR/LR/RL rotations, insertion, complexity
+-- 10. Heaps: concept, Min Heap, Max Heap, operations, heapify, Priority Queue using Heap, complexity
+-- 11. Graphs: basics, vertices/edges, directed/undirected, weighted/unweighted, representations
|   +-- Adjacency Matrix
|   +-- Adjacency List
|   +-- Graph traversal
+-- 12. Graph BFS and DFS: algorithms, comparison, applications, complexity
+-- 13. Hashing: concept, hash function/table, collisions, chaining, open addressing, basic complexity

BFS and DFS are general traversal concepts. The curriculum includes tree traversal lessons and separate graph BFS/DFS lessons; neither algorithm is exclusive to trees.

The predefined course, learning path, learning-path items, and curriculum lesson definitions are global/shared. Their lessons have `student_id = NULL`. Student-generated lessons have the authenticated student's `student_id` and remain private to that student.

The curriculum is stored in:

courses
learning_paths
learning_path_items
lessons

At application initialization, after the database schema is available, the application calls `initialize_default_curriculum(db)` in a database session. The initializer creates the predefined Data Structures course, global learning path, ordered learning-path items, and global curriculum lessons only when missing. It is deterministic and idempotent, uses stable database identities, and participates in the caller's transaction; the application startup caller commits or rolls back.

Application initialization
        ↓
initialize_default_curriculum()
        ↓
Global Data Structures Course
        ↓
Global Learning Path
        ↓
Global Learning Path Items
        ↓
Global Curriculum Lessons
        ↓
student_id = NULL

These global lesson records are structural curriculum definitions. Their generated-teaching fields (`level`, `objective`, `original_input`, `notes`, `lesson_json`, and `status`) are NULL. Initialization does not call Gemini or generate personalized lessons.

When an authenticated student opens one of these items, `POST /curriculum-lessons/{curriculum_lesson_id}/personalize` resolves or creates a private Lesson derivative for the selected level. The source curriculum row remains shared and unchanged. Derivatives link through `source_curriculum_lesson_id`, while `learning_path_id` retains its existing meaning and stays NULL on these derivatives; the source's `LearningPathItem` preserves curriculum order. A valid derivative is reused by owner/source/level. Existing assessment and video stages receive its ordinary student-owned `lesson_id`. No external retrieval or source verification is implied by lesson generation.

The predefined curriculum is shared database content and does not call an AI provider. The separate student-owned lesson-generation flow uses Groq first and may use the configured Gemini fallback under the rules below.

It is NOT implemented using topic-specific Python "if" statements.

Ad-hoc lessons are also supported.

Therefore:

lessons.learning_path_id

is nullable.

---

10. Lesson Generation

Request:

POST /lessons/generate

The client provides:

topic
level
student_input
notes

The authenticated session provides:

student_id

The authenticated React application exposes this existing operation on `/app/lessons/new` through `CreateLessonPage`. It posts the documented fields through the shared session-aware API client, then opens the returned persisted lesson through the existing lesson route. The lesson page provides the existing separate assessment and video actions; the browser never calls Gemini or media tools directly.

Flow:

API
 |
 v
lesson_service
 |
 v
lesson_generator (Groq, then eligible Gemini fallback)
 |
 v
structured lesson JSON
 |
 v
validation
 |
 v
concept normalization
 |
 v
SQLite lesson
 |
 v
filesystem lesson.json

Levels:

1 = Beginner / intuitive
2 = College / technical
3 = Advanced / deep

---

11. Video Architecture

The V1 video engine is generic.

It does NOT contain topic-specific renderers such as:

if topic == "threads":

or:

if topic == "binary_search":

The renderer operates on the generic visual primitives defined in `DATA_CONTRACTS.md` Sections 17–19. That document owns the canonical inventory and object shape.

The existing "threads_json_video.py" is only a quality/reference example.

It is NOT a dependency.

---

12. Video Teaching Philosophy

Detailed future video quality gates, visual continuity, media validation, and QA requirements are specified in [VIDEO_QUALITY_SPECIFICATION.md](VIDEO_QUALITY_SPECIFICATION.md). That specification supplements this architecture and does not change its video pipeline or contracts.

The renderer prioritizes:

- visual-first teaching,
- diagrams,
- objects,
- relationships,
- arrows,
- highlighting,
- state changes,
- transformations,
- object continuity,
- concise on-screen text,
- narration,
- code/visual relationships,
- smooth transitions,
- final summary.

The video should explain the process, not merely display paragraphs.

---

13. Video Pipeline

Lesson
 |
 v
Groq-primary Video Planner (Gemini fallback)
 |
v
Master Video Plan
 |
v
Validation
 |
v
Scene records
 |
 +------> TTS
 |
 +------> Manim
 |
 +------> subtitles
 |
 v
Actual duration synchronization
 |
 v
FFmpeg
 |
 v
Final MP4
 |
 v
Final validation

The job lifecycle now includes a silent preview-render checkpoint before audio generation: `QUEUED` → `PLANNING` → `RENDERING_SCENE_PREVIEWS` → `SCENES_RENDERED` → `GENERATING_AUDIO` → `RENDERING_SCENES` → `GENERATING_SUBTITLES` → `ASSEMBLING` → `COMPLETED`. Preview clips use `target_duration`, are provisional, and are stored separately from later audio-duration scene outputs. `SCENES_RENDERED` is active and resumable only after the persisted validated plan and all required preview artifacts have been re-verified; it is not final-video success. A single bounded worker invocation normally continues from committed checkpoints through completion or failure. Safe exits remain possible when ownership cannot be established or a status read fails; these conditions preserve the current status. A stale plan-less `PLANNING` claim is requeued only after the worker acquires its per-job OS lock, with at most one recovery. The durable `GenerationJob.planning_recovery_count` is incremented atomically with requeue; missing sidecar metadata cannot reset it, and corrupt owner metadata fails the recovery closed. No automatic retry follows a handled failure and no durable external scheduler is added. `COMPLETED` still means a final MP4 exists and passes validation.

Global curriculum lessons remain structural and retain NULL generated-content fields. The version-controlled source `data/global_lesson_content.json` supplies validated lesson content for an explicitly requested level, keyed by existing global lesson ID; the canonical source schema and resolution rules are in `DATA_CONTRACTS.md`. Student-generated lessons use their persisted content and level. A title or topic alone is insufficient.

---

14. Duration Authority

Gemini's:

target_duration

is only a target.

Current planner proposals group narration and visual changes into ordered teaching beats. A beat is a subject-neutral narration segment plus its declarative visual operations/emphasis; it is not a stack-specific abstraction or a new primitive. The canonical provider and validated shapes and the one-timed-action rule are defined in `DATA_CONTRACTS.md`. The validator binds operation ranges and order to the narration segments but does not claim that structural validity proves factual or semantic agreement.

For each new beat-based scene, the audio stage synthesizes each beat's narration separately with the existing TTS provider, measures the resulting WAV segment, concatenates the segments in order, and stores one combined AUDIO asset for the scene. Python derives contiguous beat start/end values from the measured segment durations. The combined duration must match their sum within 0.05 seconds. The server-owned timing map is persisted inside the existing `VideoPlan.plan_json` together with the corresponding audio asset and scene checkpoint; no database column or extra asset is added. The final scene renderer consumes those measured intervals and executes each beat's visual operations in declared order. Provisional `target_duration`, primitive animation durations, and proportional subtitle timing never stand in for measured beat timing. Existing stored plans without beat metadata continue through the legacy single-narration path without being rewritten.

STACK is the first example using this general contract: its renderer presents a vertical bottom-to-top stack, visible TOP indicator, alternating item colors with an accent on the current top, and explicit validated PUSH/POP state transitions. LINKED_LIST is rendered as ordered DATA/NEXT cells with color-coded fields, forward arrows, and HEAD/NULL markers; its initial GROW reveals the chain parts in order, and visible beat UPDATEs transition to the validated replacement definition. This does not make beats or planner logic topic-specific. The planner may select any closed plan-level visual profile and pacing preset according to topic, objective, and level; trusted mappings provide coordinated palettes, card geometry, typography where configured, restrained motifs, and action/hold fractions. Reference Editorial adds a chapter heading and cyan top rail, Code Laboratory uses the line-numbered literal code panel and terminal rail, and Technical Schematic applies a diagram palette and grid. CODE remains inert display text. Pacing changes visual motion only, while actual narration intervals remain authoritative. These selections persist in the existing `VideoPlan.plan_json`, with separate new-plan and legacy defaults and no migration/API field. Current renderable primitive capability is exposed by the single `RENDERABLE_PRIMITIVES` constant in `backend/video/visual_primitives.py`; contract-valid primitive types may exceed that subset and must be rejected before video-plan persistence and scene-render dispatch when unsupported. Because planning runs inside a generation job, that job may already exist when capability validation rejects a proposal. Real 3D camera work and mathematical plots remain unsupported because the current contract has no camera/spatial or plot-coordinate representation.

The actual TTS duration is authoritative for narration timing.

Example:

target_duration = 6.0 sec
actual_audio_duration = 7.4 sec

Final scene timing:

7.4 sec

The system MUST NOT truncate narration merely to satisfy Gemini's target duration.

---

15. Background Video Jobs

Video generation is started using:

FastAPI BackgroundTasks

The request creates a "generation_job".

The background worker opens its own database session.

It MUST NOT reuse the request-scoped SQLAlchemy session after the HTTP request finishes.
The API registers `run_video_generation_job(generation_job_id: str) -> None` with FastAPI `BackgroundTasks` only after the job-creation transaction commits, and passes only the job ID. The worker owns its sessions and uses short transactions; one bounded invocation normally advances through the committed stages until `COMPLETED` or `FAILED`. If an unexpected error occurs while the worker holds the job lock, it compare-and-sets a readable active job to the existing safe `FAILED` code. If ownership or current status cannot be established, it preserves the row and exits safely. Step 7F.10 commits `VideoScene.status = SYNCHRONIZED` only after every ordered scene passes; it does not create or alter media. Step 7F.11 burns the separate SRT assets into a lesson-level final MP4 and persists a `FINAL_VIDEO` asset, while leaving the job in `ASSEMBLING`. Step 7F.12 freshly validates that plan-owned output and its source timeline, then compare-and-sets the job to `COMPLETED`. A per-job thread/file lock serializes concurrent invocations. Duplicate POSTs for any active job retain the same 409 envelope and may re-dispatch its job ID; a live worker makes that dispatch a bounded no-op. Windows lock contention waits up to three seconds, then returns without changing the owner’s status. A plan-less stale `PLANNING` claim can be requeued once after exclusive lock acquisition proves its prior owner is gone; its count is durable in `GenerationJob.planning_recovery_count` and independent of owner-sidecar retention. Missing sidecar metadata does not reset the count; corrupt metadata fails recovery closed. `FAILED` is never retried automatically. FastAPI background execution remains process-local and non-durable; no scheduler recovers an interrupted active job without a later duplicate request.

The request's explicit level is persisted as the job's nullable `requested_level`. At worker start, a global curriculum lesson uses this persisted level and fails safely if it is missing; a student-generated lesson uses its stored lesson level and rejects a conflicting persisted request level. The worker commits the `PLANNING` claim before provider work. It commits the validated plan, scene records, job-plan link, and `RENDERING_SCENE_PREVIEWS` transition together; it does not hold a SQLite write lock during provider work. It renders silent clips at `target_duration`, verifies and records each clip, and advances to `SCENES_RENDERED` only after the complete preview checkpoint passes. Within the same bounded worker invocation, it revalidates previews, remains `GENERATING_AUDIO` while WAVs are generated/reused and checked, then advances to `RENDERING_SCENES` only after the complete correctly owned AUDIO asset set, readable files, scene status, and measured/stored durations pass the DATA_CONTRACTS.md gate. It then performs Step 7F.8: scenes render in sequence using each verified persisted `VideoScene.actual_duration`, carry serialized visual state across boundaries, and persist a `VIDEO` asset with `VideoScene.status = RENDERED`. The worker advances to `GENERATING_SUBTITLES` only after the entire output set is verified. It performs Step 7F.9 next, creates or reuses deterministic proportional SRT assets using verified audio duration, verifies the complete subtitle set, and advances to `ASSEMBLING`. While the job remains `ASSEMBLING`, Step 7F.10 freshly verifies ownership, readability, ordering, duration, and SRT bounds of each separate VIDEO/AUDIO/SUBTITLE asset, then commits every scene as `SYNCHRONIZED`; no media is modified. Step 7F.11 assembles those ordered synchronized inputs, burns subtitles into the approved 1280×720/30 FPS H.264/AAC profile, and safely publishes the lesson-level `final_video.mp4` as a plan-owned `FINAL_VIDEO` asset. It reuses only a matching, recorded, freshly verified output and leaves the job `ASSEMBLING`. Step 7F.12 revalidates that asset and the ordered source timeline with fresh FFprobe/FFmpeg checks before completing the job. The existing renderer's `low_quality` profile remains a temporary intermediate-clip choice, not the final-output profile. File publication and SQL persistence have an orphan crash window, and unrecorded outputs are preserved. The API registers the worker after commit; duplicate requests may re-dispatch any active job using the same 409 response, and the per-job lock prevents a live-owner takeover.

Pipeline:

POST video
 |
 v
create generation_job
 |
 v
return QUEUED
 |
 v
BackgroundTasks
 |
 v
open new DB session
 |
 v
PLANNING (implemented planning/persistence stage)
 |
v
RENDERING_SCENE_PREVIEWS (silent preview rendering)
 |
 v
SCENES_RENDERED (verified, resumable preview checkpoint)
 |
 v
GENERATING_AUDIO (audio generation/verification; status alone is not completion)
 |
 v
RENDERING_SCENES (audio-duration scene clips; advances after verified scene assets)
 |
 v
GENERATING_SUBTITLES
 |
 v
ASSEMBLING
 |
 v
assemble and persist FINAL_VIDEO (still ASSEMBLING)
 |
 v
validate final MP4
 |
 v
COMPLETED

---

16. Generation Job States

Exactly:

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

17. Video Plan States

Exactly:

PLANNED
VALIDATED
FAILED

---

18. Scene States

Exactly:

PLANNED
VALIDATED
AUDIO_GENERATED
RENDERED
SYNCHRONIZED
FAILED

---

19. Assessment Architecture

Assessment flow:

Lesson
 |
 v
Question Generator
 |
 v
Assessment
 |
 v
Student Attempt
 |
 v
Answers
 |
 v
Evaluator
 |
 v
Persisted Results + Learning History + Knowledge Updates

Assessment scoring is deterministic. On successful submission, the same serialized SQLite transaction commits answer/result rows, assessment and attempt statuses, the completion event, concept-level Knowledge updates, and `KNOWLEDGE_UPDATED` history events. The evaluator's persisted question `concept_id` is the sole evidence attribution source. Rejected, incomplete, duplicate, or failed submissions leave no partial result or mastery update. Recommendation generation remains separate.

Initial supported question types:

MCQ
FILL_BLANK
SHORT_ANSWER
CODE_OUTPUT

V1 implementation may prioritize:

MCQ
SHORT_ANSWER

The database contract still supports all four.

---

20. Knowledge Architecture

Knowledge is represented using three layers:

GLOBAL CONCEPT GRAPH
        |
        v
STUDENT KNOWLEDGE
        |
        v
LEARNING HISTORY

The global graph is shared.

Student mastery is individual.

Learning history records evidence/events.

---

21. Mastery

Mastery is represented by:

0.00 - 1.00

Formula:

new_mastery =
    old_mastery * 0.4
    +
    new_evidence * 0.6

Python performs this calculation.

Gemini does not.

Statuses:

0.00 - 0.24  UNKNOWN
0.25 - 0.49  WEAK
0.50 - 0.74  DEVELOPING
0.75 - 0.89  STRONG
0.90 - 1.00  MASTERED

---

22. Evidence

Assessment evidence is calculated from evaluated answers.

For each concept:

evidence_score =
earned_marks_for_concept /
available_marks_for_concept

Every assessment question has exactly one authoritative `concept_id`. All earned and available marks for that question belong entirely to that concept. V1 does not split marks or evidence across concepts.

Video watching alone does NOT produce mastery evidence.

The authenticated knowledge graph is assembled read-only from global curriculum lessons plus the current student's private lessons, their persisted lesson-concept links, and concept relationships whose endpoints are visible in that graph. Global structural lesson level remains null and must be chosen explicitly for an assessment. A missing student/concept Knowledge row means no assessment evidence; it is not an `UNKNOWN` mastery record.

---

23. Recommendations

The deterministic Recommendation Engine reads the authenticated student's persisted Knowledge, assessment attempts, accessible lesson-concept mappings, existing prerequisite graph, and valid owned/shared path context. It emits explainable candidates only; the Recommendation Service serializes reconciliation and persists recommendation rows plus history events. GET recommendation/dashboard requests may materialize current candidates idempotently; they do not call Gemini or mutate assessment/mastery/progress. Completion changes only the recommendation and its history event.

Candidate flow:

Assessment
 |
 v
Weak Concept
 |
 v
Prerequisite Check
 |
 +---- missing prerequisite
 |          |
 |          v
 |     remedial recommendation
 |
 +---- prerequisite adequate
            |
            v
       next lesson

Prerequisites recommend or warn.

They do not hard-lock the student from learning.

There is no course enrollment table. The dashboard presents active shared curriculum and student-owned paths as available, not enrolled. It reuses Progress and History service outputs. Path/course percentages use required learning-path-item rows as their denominator and completed assessment attempts as evidence; overall progress keeps the existing accessible-lesson denominator. No enrollment, progress, or mastery values are fabricated.

---

24. Final Video Validation

A video job can become:

COMPLETED

only when:

1. all required scenes succeeded,
2. scene assets exist,
3. FFmpeg assembly succeeded and a FINAL_VIDEO asset was persisted,
4. final MP4 exists,
5. final MP4 is readable and passes the separate final-validation gate,
6. final video has valid video stream,
7. final video has valid audio stream.

Otherwise:

FAILED

---

25. Filesystem

Generated files use:

generated/
  students/
    {student_id}/
      lessons/
        {lesson_id}/
          input.json
          lesson.json
          video_plan.json
          scenes/
            scene_000001/
              scene_000001.wav
              scene_000001.srt
              scene_000001.mp4
          final_video.mp4

Database stores references to these files.

---

26. V1 Environment

Recommended implementation environment:

Python 3.12.x
Manim 0.19.x
FFmpeg
ffprobe

FFmpeg and ffprobe must be available to the backend process.

---

27. Architecture Freeze Rule

After implementation begins:

- no route changes,
- no database field changes,
- no status changes,
- no ID changes,
- no JSON contract changes,
- no module responsibility changes

without first updating every affected contract document.

The source-of-truth order is:

ARCHITECTURE
    ↓
DATABASE_SCHEMA
    ↓
KNOWLEDGE_GRAPH
    ↓
DATA_CONTRACTS
    ↓
API_CONTRACTS
    ↓
MODULES
    ↓
AI_CODE_GENERATION_RULES
    ↓
PYTHON IMPLEMENTATION

If a conflict exists, implementation stops until the documents are reconciled.
