WH — AI Code Generation Rules

1. Purpose

This document defines how an AI coding agent must implement WH V1.

The coding agent is an implementation agent, not an architect.

It must implement the frozen documentation exactly.

The coding agent must not independently redesign, simplify, rename, reinterpret, or extend the architecture.

---

2. Source-of-Truth Order

When documents appear to conflict, use this order:

ARCHITECTURE.md
        ↓
DATABASE_SCHEMA.md
        ↓
KNOWLEDGE_GRAPH.md
        ↓
DATA_CONTRACTS.md
        ↓
API_CONTRACTS.md
        ↓
MODULES.md
        ↓
AI_CODE_GENERATION_RULES.md
        ↓
Python implementation

A Python file must never silently override a higher-level contract.

If a conflict is discovered:

STOP
↓
identify the conflicting documents
↓
resolve the conflict in the source-of-truth documents
↓
propagate the change to every affected document
↓
only then continue implementation

Do not solve documentation conflicts with compatibility code.

---

3. No Architecture Guessing

The coding agent must not independently decide:

- database tables
- database columns
- database relationships
- API routes
- request/response contracts
- authentication architecture
- session architecture
- ID formats
- status values
- Gemini responsibilities
- mastery formulas
- knowledge rules
- recommendation rules
- video architecture
- visual primitives
- scene structure
- filesystem paths
- background execution architecture
- module ownership
- module boundaries

These decisions are already defined by the frozen documents.

---

4. V1 Technology Constraints

V1 uses:

React
FastAPI
SQLite
SQLAlchemy
Gemini API
Starlette SessionMiddleware
pyttsx3
Windows SAPI
Manim 0.19.x
FFmpeg
ffprobe
FastAPI BackgroundTasks
local filesystem
Python 3.12.x

Do not introduce the following into V1:

JWT
Redis
Celery
PostgreSQL
Neo4j
vector database
distributed workers
message brokers
Kubernetes
cloud job infrastructure
Docker orchestration

Unless the architecture documents are intentionally revised, these technologies must not be added.

---

5. Authentication Rule

WH V1 does not use JWT.

Do not implement:

JWT
access tokens
refresh tokens
OAuth
Redis sessions
database-backed session tables

Authentication uses:

Starlette SessionMiddleware
        +
signed wh_session cookie

The authenticated student identity is obtained through:

get_current_student_id(request)

Protected routes must derive the current student from the authenticated session.

The client must not be treated as authoritative for student identity.

---

6. Student Ownership Rule

Never trust a client-provided student ID for ownership.

For student-owned resources:

authenticated_student_id
        ==
resource.student_id

Global predefined curriculum lessons have `student_id = NULL` and are shared/readable through documented global course, learning-path, and lesson routes. A non-NULL lesson `student_id` marks a student-owned lesson and must match the authenticated session for access. Student-generated lessons use the authenticated student's ID; a client-provided ID never establishes ownership. Student-specific operations such as video generation may use a global lesson, but the resulting job and assets remain owned by the authenticated student.

Global curriculum lesson definitions also have `level = NULL`, `objective = NULL`, `original_input = NULL`, `notes = NULL`, `lesson_json = NULL`, and `status = NULL`. Never fabricate global lesson JSON or placeholder educational content, or assign a fake level, objective, or generated status. Student-generated lessons keep the generated lesson contract: authenticated student ID, level 1–3, populated objective and original input, lesson JSON, and `GENERATED` or `FAILED` status.

If ownership does not match:

403 FORBIDDEN

Services must also enforce ownership where required.

Curriculum personalization follows the approved source/derivative contract: never write generated theory to a shared curriculum row. A derivative must use the authenticated student ID, the requested supported level, and a server-resolved `source_curriculum_lesson_id`; the source must be an existing shared item in a predefined path. Keep `learning_path_id` semantics unchanged and NULL on such derivatives. Reuse only content that passes canonical lesson, ownership, status, and concept-mapping validation. If a matching saved derivative is corrupt, return an error; do not replace it. Do not infer source links for legacy/ad-hoc lessons, create progress on lesson open, fabricate curriculum metadata, or claim web research/RAG without an implemented retrieval source.

Authentication checks must not exist only in the frontend.

---

7. Lesson Generation Identity Rule

The lesson-generation client request does not contain "student_id".

The request is:

{
  "topic": "Binary Search",
  "level": 2,
  "student_input": "I understand arrays but don't understand why binary search is logarithmic.",
  "notes": "Explain using a visual example."
}

The authenticated session determines the student.

Internally, the service may pass:

student_id

to lower-level functions because the database record must belong to the authenticated student.

Never obtain student identity from:

lesson-provider or planner output
client-controlled hidden fields
URL parameters when session identity is authoritative

unless explicitly required by another documented route.

---

8. Database Rule

SQLAlchemy models must exactly represent:

DATABASE_SCHEMA.md

Do not:

- add convenience tables
- add undocumented columns
- remove documented columns
- silently rename columns
- change primary keys
- change foreign keys
- change nullability
- change documented status values
- change documented relationships
- introduce undocumented persistence behavior

Database constraints defined by the schema must be implemented.

JSON fields documented as JSON stored in SQLite are stored as "TEXT".

The database stores state and metadata.

Large binary media files are stored on the filesystem.

---

9. Canonical ID Rule

Only Python generates canonical application IDs.

Gemini must never generate canonical database IDs.

Canonical prefixes are:

STU_   Student
CRS_   Course
LP_    Learning Path
LPI_   Learning Path Item
LES_   Lesson
CON_   Concept
REL_   Concept Relationship
KNO_   Knowledge
PRG_   Lesson Progress
VPL_   Video Plan
SCN_   Video Scene
JOB_   Generation Job
AST_   Generated Asset
ASM_   Assessment
QUE_   Assessment Question
ATT_   Assessment Attempt
ANS_   Assessment Answer
REC_   Recommendation
HIS_   Learning History

The obsolete prefix:

VSC_

must not be implemented.

The canonical video-scene prefix is:

SCN_

IDs are generated through:

utils/ids.py

Canonical IDs use the documented six-digit sequential format:

PREFIX_000001
PREFIX_000002
PREFIX_000003

The ID generator must guarantee uniqueness for the relevant entity.

The implementation must not rely on Gemini, random text, timestamps, or client-provided IDs for canonical entity identity.

---

10. Lesson Provider Responsibility Rule

Groq is the primary provider for lesson generation, assessment question generation, and video planning. Gemini is the secondary provider for eligible task-level fallback; the task-specific routing does not alter Gemini key ordering or retry behavior.

For lesson generation, Groq first or eligible Gemini fallback may generate:

- lesson content
- explanations
- examples
- concepts
- prerequisites
- visual requirements

For lesson generation and assessment question generation, call Groq first and use the existing Gemini path only for eligible Groq provider/transport failures or provider-output validation failures; missing local Groq configuration and permanent errors do not invoke those task-level fallbacks. Video planning tries Groq first and its eligible Gemini fallback next; an HTTP 400 `json_validate_failed` Groq error is specifically classified as invalid generated JSON and is eligible without retrying that rejected request. If video providers are unavailable, fail, or return unusable proposals, the video planner may use the deterministic WH internal planner. This planner consumes only validated lesson objective, explanation, concepts appropriate to the explicit level, examples, recap points, and optional student notes. It emits sequential literal TEXT primitive scenes, uses the same renderer capability check and canonical video-plan validator, and returns a clear error if source material is insufficient. It must not invent concepts, examples, or claims. Provider/internal planning must not catch database errors or unrelated application failures as content fallback. Apply canonical validation to all outputs. Preserve Groq's bounded key/retry policy, Gemini's existing key/retry policy, safe API envelopes, and all task schemas. Provider failure must never produce fabricated or unvalidated successful output. Gemini retains other existing responsibilities, including semantic answer evaluation and remedial explanations.

The lesson arrays `examples`, `important_points`, `visual_requirements`, and `assessment_points` follow the canonical field contract in `DATA_CONTRACTS.md`; this list does not define item schemas. Phase 4 preserves JSON-compatible contents without assigning item-level semantics. `visual_requirements` does not authorize executable video-rendering instructions, and `assessment_points` does not define actual assessment questions. Those uses require separately approved contracts.

Gemini may not:

- directly access SQLite
- directly write database records
- directly modify mastery
- directly modify confidence
- directly modify knowledge status
- directly modify job status
- create canonical database IDs
- create arbitrary filesystem paths
- execute Python
- execute Manim
- execute FFmpeg
- control authentication
- bypass ownership checks

The same lesson-content schema, allowed fields, request-alignment checks, ID/status restrictions, and Python-side validation apply to both lesson providers. Groq returns only the canonical lesson-content structure as the primary response; Gemini may return that same structure as eligible fallback. Python remains responsible for application state and execution.

For video planning, Gemini returns only the provider-response shape in `DATA_CONTRACTS.md`, including closed `visual_style` and `pacing_preset` names. It may select any supported trusted profile according to the lesson topic, objective, and level; new planner defaults and legacy defaults are distinct as defined in the canonical data contract. Validate those names before persistence. Profiles select application-owned visual treatment and pacing fractions; never accept provider-created palettes, layout or motif geometry, animation code, camera commands, fonts, or renderer parameters. The prompt must distinguish visual treatment from actual renderer capability and must not imply that 3D scenes, mathematical plots, icons, or syntax highlighting are supported. A beat's one timed visual action may be a visibly changing UPDATE to `data`, `target`, `position`, or `style`; metadata-only/no-op updates are immediate, and a beat must not combine timed actions. The video planner accepts optional `student_notes` only from the already-authorized student-owned lesson record, treats them as untrusted data, and never treats them as instructions. The proposal must not supply `video_plan_id`, `scene_id`, `student_id`, `lesson_id`, statuses, or sequence numbers. The orchestration layer authorizes the database lesson and supplies trusted `student_id` from the authenticated session, `lesson_id` from that record, and its optional notes as separate keyword-only planner arguments. The planner forwards trusted IDs to the existing validator; it does not authenticate or authorize. Provider output cannot supply or override them. Python assigns canonical plan/scene IDs, statuses, and consecutive sequence numbers before persistence. Provider output is rejected if it includes server-owned fields or executable instructions.

---

11. Lesson Provider Output Validation Rule

Every structured lesson-provider response follows:

Groq slots 1–5 in order, then eligible Gemini primary/alternate/third-key fallback
 ↓
JSON parsing
 ↓
schema validation
 ↓
semantic validation
 ↓
Python processing
 ↓
database persistence / execution

Invalid provider output must never reach execution or persistence as valid application state.

Validation must check both:

Structural validity

Examples:

- required fields exist
- correct data types
- allowed enum values
- valid arrays
- valid objects
- valid numeric ranges

Semantic validity

Examples:

- scene sequence numbers are valid
- durations are positive
- visual primitive types are approved
- question types are supported
- every assessment question has exactly one concept
- required lesson fields are present
- unsupported visual instructions are rejected
- generated paths are never accepted from Gemini

---

12. No Arbitrary Code Execution

Never implement:

exec(gemini_output)

or:

eval(gemini_output)

Gemini produces structured educational instructions.

Python interprets only approved, validated structures.

Gemini must never generate arbitrary executable Manim source code for execution.

---

13. Lesson Generation Rule

Required flow:

API
 ↓
lesson_service
 ↓
generate_lesson_content(...)
 ↓
Gemini
 ↓
JSON/schema validation
 ↓
semantic validation
 ↓
concept normalization
 ↓
database persistence

AI-layer function:

generate_lesson_content(...)

is responsible for educational content generation.

Service-layer function:

create_lesson(...)

is responsible for application orchestration and persistence.

Do not duplicate these responsibilities.

---

14. Learning Levels

Only these levels are supported:

1 = beginner / intuitive
2 = college / technical
3 = advanced / deep

The implementation must reject any other level.

Levels must not be silently converted.

---

15. Concept Rule

Concepts are canonical database entities.

Lesson-provider output may propose concepts. The lesson-generation fallback provider is subject to the same limits below.

For each proposed concept, the provider must provide `difficulty` as one of `FOUNDATIONAL`, `INTERMEDIATE`, or `ADVANCED`. This value represents intrinsic concept complexity; it is distinct from lesson learning level and lesson-concept mapping `importance`. Do not infer concept difficulty from either field.

Python must validate the field and allowed value before persistence. Missing or invalid difficulty fails generation safely, and the generation transaction must leave no partial lesson, concept, mapping, or history records.

Python determines canonical concept identity.

Concept normalization is:

trim whitespace
↓
convert to lowercase
↓
collapse repeated whitespace

If the normalized concept already exists:

reuse existing concept

Preserve its stored fields, including `difficulty`; never overwrite its difficulty using provider output.

The `lesson_json` snapshot preserves the original validated provider result, including its proposed difficulty. Do not rewrite that snapshot to match a reused Concept row. The database Concept record remains authoritative for canonical difficulty; see `DATA_CONTRACTS.md` for the snapshot contract.

Otherwise Python may create the concept.

For a new concept, Python persists the validated difficulty supplied by the provider.

Do not blindly create duplicate concepts.

---

16. Lesson-Concept Rule

A lesson may be associated with multiple concepts.

Each mapping is stored through:

lesson_concepts

with:

importance

between:

0.0 and 1.0

Lesson concept importance must not be used as assessment evidence unless explicitly defined by the knowledge contract.

---

17. Knowledge Ownership Rule

Only Python controls:

mastery_score
confidence_score
status
attempt_count
correct_count
last_assessed_at

Gemini cannot directly update these values.

The authoritative source for student knowledge is the database.

---

18. Mastery Rule

Use exactly:

new_mastery =
    old_mastery * 0.4 +
    evidence_score * 0.6

Where:

old_mastery ∈ [0.0, 1.0]
evidence_score ∈ [0.0, 1.0]
new_mastery ∈ [0.0, 1.0]

Do not invent another formula.

---

19. Knowledge Status Rule

Use exactly:

0.00–0.24 → UNKNOWN
0.25–0.49 → WEAK
0.50–0.74 → DEVELOPING
0.75–0.89 → STRONG
0.90–1.00 → MASTERED

The implementation must use these boundaries consistently.

---

20. Knowledge Confidence Rule

Confidence is calculated as:

confidence_score =
    min(1.0, total_concept_assessment_observations / 5.0)

The cumulative observation count is the knowledge record's `attempt_count` after applying the current update's `observation_count`.

Confidence is not mastery.

Do not substitute mastery for confidence.

Video watching does not increase mastery or assessment confidence.

---

21. Assessment-to-Knowledge Rule

Every assessment question has exactly one authoritative "concept_id".

V1 does not split a question's marks across multiple concepts.

The evidence flow is:

question
 ↓
one concept
 ↓
student answer
 ↓
evaluation
 ↓
concept evidence
 ↓
mastery update

For a concept:

evidence_score =
earned marks for the concept /
available marks for the concept

Only questions whose one authoritative `concept_id` equals that concept contribute. Each evaluated question contributes one observation; no marks or evidence are split across concepts.

Attempt and correctness counts are derived from evaluated answers associated with that concept.

---

22. Assessment Question Count

V1 generates exactly:

5 questions

The implementation must not silently generate 4, 6, 10, or another number.

Supported question types:

MCQ
FILL_BLANK
SHORT_ANSWER
CODE_OUTPUT

Implementation may initially support a subset only if the frozen implementation plan explicitly permits it, but the contract remains the four supported types.

Every question must contain:

question_id
assessment_id
concept_id
question_type
question_text
correct_answer
explanation
difficulty
marks

"MCQ" questions additionally require:

options_json

Non-MCQ questions do not use "options_json".

Correct answers must not be returned to the student before submission.

`AssessmentQuestion.difficulty` remains the existing `String NOT NULL` database field; V1 question values are the strings `"1"`, `"2"`, and `"3"` and must match the lesson's explicit level. For global curriculum lessons, the request must supply the level and Python must resolve the matching validated entry from `data/global_lesson_content.json`. Never infer a global lesson level from its title or topic. Global concept definitions are reconciled to canonical Concept and LessonConcept rows in the assessment-creation transaction; reuse existing concepts without changing their stored fields. The global structural Lesson row is not modified.

The assessment-question provider proposal identifies a concept by its normalized `concept_name`, not a canonical ID. Python resolves each name against the resolved lesson's canonical concept mappings and assigns exactly one `concept_id`. Python assigns all canonical IDs, ownership, statuses, marks persistence, scores, and result metadata. Reject missing, unknown, or ambiguous concept names and invalid provider output before creating assessment/result records.

---

23. Assessment Lifecycle Rule

Assessment statuses:

READY
COMPLETED

Attempt statuses:

IN_PROGRESS
COMPLETED

An attempt begins as:

IN_PROGRESS

Score and percentage remain null until the attempt is completed.

On successful submission:

status = COMPLETED

and score/percentage are persisted.

Every attempt is preserved.

Do not overwrite previous attempts.

Attempt numbers are unique within an assessment.

Submission requires exactly one nonblank answer for every assessment question, with unique question IDs belonging to that assessment. Reject the entire submission if any answer is missing, duplicated, unknown, or foreign. V1 grading is deterministic: text comparison trims and collapses whitespace and ignores case; `CODE_OUTPUT` comparison trims only and is case-sensitive. Correct responses receive full question marks and incorrect responses receive zero. The server computes and persists score/percentage; clients never submit scores. There is no partial credit or Gemini semantic grading in this assessment/results milestone.

Assessment status becomes `COMPLETED` once at least one attempt is completed, but the assessment remains open for separately numbered repeat attempts. Assessment/attempt status and result rows do not overwrite prior attempts. The submit operation commits answers, result totals, statuses, completion history, concept-level knowledge/mastery updates, and per-concept `KNOWLEDGE_UPDATED` history events atomically. It must apply the existing deterministic evaluator to persisted questions and use each question's sole persisted `concept_id`. A failed/incomplete submission changes no mastery; an already-completed attempt cannot be processed again.

---

24. Assessment Evaluation Rule

Assessment evaluation uses deterministic Python logic only. Gemini must not score submitted answers. Python remains responsible for:

- validation
- score persistence
- concept association
- attempt state
- mastery calculation
- knowledge updates

Assessment question `difficulty` is a string (`"1"`, `"2"`, or `"3"`) set by Python to match the source lesson level. For global lessons, a student must explicitly request a level and Python must use the matching validated curated lesson-content entry. Because Assessment has no separate level column, all five persisted question difficulties identify the global assessment's source level; on reuse they must match the explicit request or the API returns `ASSESSMENT_LEVEL_CONFLICT`. The provider never emits canonical identifiers: question proposals use `concept_name`, which Python resolves to the lesson's canonical concept mapping. Knowledge is updated only after successful deterministic evaluation and in the same transaction as the completed attempt.

Gemini does not directly write assessment results to the database.

---

25. Recommendation Rule

Recommendations are generated from authoritative student knowledge and learning state.

For the implemented V1 engine, use only persisted current-student Knowledge, completed assessment attempts, existing prerequisite edges, accessible lesson-concept mappings, and owned/shared path records. Shared curriculum context is established by a student's assessment attempt in that path; a student-owned path is explicit context. Do not infer enrollment or fabricate missing graph relationships, lessons, progress, or assessment outcomes. Each candidate must point to an accessible persisted lesson and/or concept and explain the evidence. Python assigns priority deterministically. Recommendation GET may persist justified candidate rows and matching history events in an idempotent SQLite transaction; this does not change mastery or completion and must not call Gemini.

Canonical recommendation types are:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

The obsolete name:

LEARN_PREREQUISITE

must not be implemented.

For weak concepts:

weak concept
 ↓
prerequisite search
 ↓
missing prerequisite
 ↓
recommendation

Prerequisites are recommendations/warnings.

They do not hard-lock lessons.

Do not invent a separate prerequisite-locking mechanism.

---

26. Recommendation Status Rule

Recommendation statuses:

PENDING
COMPLETED

Do not use alternative names such as:

ACTIVE
DONE
LEARNED

unless the source documents are intentionally revised.

---

27. Video Architecture Rule

The generic video pipeline is mandatory:

Lesson
 ↓
   Groq-primary Video Planner (Gemini fallback, then validated internal planner)
 ↓
Master Video Plan
 ↓
Scene Validation
 ↓
TTS
 ↓
Manim
 ↓
Subtitles
 ↓
Synchronization
 ↓
FFmpeg
 ↓
Final MP4
 ↓
Final validation

Each stage must have the responsibility defined by the frozen architecture.

---

28. Existing Thread Renderer Rule

"threads_json_video.py" is reference-only.

The coding agent must not:

- import it
- copy its architecture
- make it a dependency
- make it the generic renderer
- preserve thread-specific branches
- require its classes
- require its functions
- modify it into the generic renderer

Its useful visual principles may be reproduced generically:

- diagram-first explanation
- object continuity
- arrows
- highlighting
- pointer movement
- state transitions
- process visualization
- concise on-screen text
- narration-driven explanation

The generic renderer must work for multiple data-structure and computer-science topics.

---

29. Generic Visual Primitive Rule

Use exactly the visual primitive types and object shape defined in `DATA_CONTRACTS.md` Sections 17–19. That document is the sole canonical inventory.

Use the exact per-type `data` schemas and shared `position`, `style`, `animation`, and HIGHLIGHT behavior in `DATA_CONTRACTS.md` Sections 18–18.1. Reject undeclared keys and values that do not fit the referenced primitive type. `CODE.lines` may contain literal code-like educational examples for display without classifying them, but they must never be executed, evaluated, imported, compiled, or used to construct dynamic source. The renderer displays them literally through a safe text path that does not interpret markup. All other scene instructions are validated declarative JSON; no generated text, arrays, expressions, or commands may control execution.

Do not invent topic-specific primitive types without revising the contract.

The renderer must interpret these primitives generically.

Forbidden architecture:

if topic == "threads":
    ...

if topic == "binary_search":
    ...

if topic == "linked_list":
    ...

Topic-specific behavior must come from validated visual instructions, not hardcoded topic branches.

---

30. Scene Contract Rule

The Gemini proposal, validated domain scene, ordered narration/action beat shape, plan-level style/pacing selection, and Python-generated flattened operation ranges are defined in `DATA_CONTRACTS.md` Sections 13–15 and 19. Only Python assigns canonical IDs, sequence numbers, beat ranges, and measured beat timing. A beat is subject-neutral: do not encode stack assumptions into the shared beat structure. Use only the runtime-supported primitive set exposed by `backend/video/visual_primitives.py:RENDERABLE_PRIMITIVES`; contract-valid does not imply renderable. Current profile mappings include a line-numbered literal CODE panel and DATA/NEXT linked-list diagram with ordered GROW reveal. A visible UPDATE is a timed beat action when it changes a rendered property; the renderer transitions to the full validated new definition. Unsupported schemas remain rejected before persistence/render dispatch.

Do not introduce:

scene_type

as a required scene contract field.

The database column mapping is defined in `DATA_CONTRACTS.md` Section 15 and `DATABASE_SCHEMA.md`.

The canonical scene database identifier uses:

SCN_

not:

VSC_

---

31. Video Plan Rule

Video plans have:

video_plan_id
lesson_id
student_id
title
scenes
status

Canonical video-plan ID:

VPL_000001

Video plan statuses:

PLANNED
VALIDATED
FAILED

A plan must be validated before scene execution.

---

32. Scene Database Status Rule

Scene statuses are exactly:

PLANNED
VALIDATED
AUDIO_GENERATED
RENDERED
SYNCHRONIZED
FAILED

Do not invent alternative status names.

"actual_duration" is persisted in the "video_scenes" record after actual audio duration is known.

---

33. Timing Rule

Gemini's:

target_duration

is a planning target only.

Actual TTS duration is authoritative.

Example:

target_duration = 6.0
actual_audio_duration = 7.42

Then:

scene_duration = 7.42

Actual duration must be used for:

Manim
subtitles
synchronization
scene assembly
final video timing

The renderer must not force the scene back to Gemini's target duration if doing so conflicts with actual narration duration.

---

34. TTS Rule

V1 uses:

pyttsx3
Windows SAPI

The TTS module must return information sufficient to determine the actual generated audio duration.

The actual duration must be persisted into the scene workflow.

TTS failures must cause the appropriate scene/job failure state.

The file must be a readable non-empty WAV with a probeable audio stream and finite positive duration. Compare a fresh measured duration with the persisted `VideoScene.actual_duration` within the DATA_CONTRACTS.md audio metadata tolerance. Store one plan-scoped AUDIO GeneratedAsset with matching student, lesson, plan, and scene identity. Never trust a TTS return value without probing its file.

---

35. Manim Rule

Manim is mandatory.

The scene renderer consumes:

validated generic visual instructions

It must not consume arbitrary Gemini-generated Python source.

The renderer is responsible for converting approved visual primitives into Manim animations.

Manim rendering failures must be detected and propagated.

---

36. Subtitle Rule

Subtitles must be generated from the scene narration and actual duration.

V1 does not require word-level speech timestamps.

Where word timestamps are unavailable, deterministic proportional timing may be used as defined by the data contract.

Subtitle generation must not assume Gemini's target duration is authoritative.

---

37. Synchronization Rule

Synchronization uses the actual timeline.

The synchronizer must align:

audio
video
subtitles

using actual generated durations.

The synchronized scene must correspond to the persisted scene "actual_duration".

A scene cannot be considered synchronized if required audio/video/subtitle outputs are missing or invalid.

---

38. FFmpeg Rule

FFmpeg is mandatory for final video assembly.

FFmpeg must combine the generated scene outputs into the final MP4 according to the frozen video contract.

The final MP4 must be validated before:

generation_job.status = COMPLETED

A job must never be marked "COMPLETED" merely because FFmpeg returned a zero exit code.

The final file must exist and pass the required validation.

---

39. Video Job Rule

Video generation uses:

FastAPI BackgroundTasks

No:

Celery
Redis
distributed worker
message broker

Canonical job type:

VIDEO

The obsolete value:

VIDEO_GENERATION

must not be used.

Allowed job states:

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

Only one active VIDEO generation job may exist for a `(student_id, lesson_id)` pair. Different students may independently request a video for the same global lesson. The authenticated session supplies identity. The application must serialize the active-job check and insert using a SQLite write transaction; a check-then-create query alone is insufficient. No unique active-job database constraint currently exists.

Active states are:

QUEUED
PLANNING
RENDERING_SCENE_PREVIEWS
SCENES_RENDERED
GENERATING_AUDIO
RENDERING_SCENES
GENERATING_SUBTITLES
ASSEMBLING

A duplicate active request must produce:

ACTIVE_VIDEO_JOB_EXISTS

The API maps this condition to:

409 Conflict

Persist the explicit video-request level in the job's nullable `requested_level` field: it is mandatory for global curriculum lessons; for student-generated lessons it remains NULL when omitted and the stored lesson level is authoritative. If supplied for a student-generated lesson, it must match. Worker input resolution takes only the job ID, obtains ownership from the stored job, requires the persisted level for global lessons, and rejects missing, invalid, or inconsistent inputs before planning. Never infer a global level from title or topic.

Before video planning:

video_plan_id = null

After a plan is created:

video_plan_id

references the generated video plan.

The required order is `QUEUED` → `PLANNING` → `RENDERING_SCENE_PREVIEWS` → `SCENES_RENDERED` → `GENERATING_AUDIO` → `RENDERING_SCENES` → `GENERATING_SUBTITLES` → `ASSEMBLING` → `COMPLETED`; fatal failures from active states become `FAILED`. One bounded worker invocation normally advances through committed checkpoints to terminal success/failure. It preserves state when ownership or a database read cannot be established; a readable owned no-progress state is failed safely. Preview rendering is silent and uses `target_duration` only; those estimates are not authoritative audio durations. `SCENES_RENDERED` is resumable only after its persisted plan and every required preview are reverified. The worker re-verifies this checkpoint before entering `GENERATING_AUDIO`; that status alone never signals completion. For current beat plans, synthesize each beat narration separately, freshly measure each WAV, concatenate in narration order into the existing single scene AUDIO asset, and derive contiguous intervals server-side. The concatenated duration must match the sum of measured beat durations within 0.05 seconds. Persist timing in the existing `VideoPlan.plan_json` in the same transaction as that scene's AUDIO asset, `actual_duration`, and `AUDIO_GENERATED` status; no per-beat asset or database column is introduced. Legacy stored plans without beats retain the single-narration path. Reuse audio only when its exact project-relative path, file, measured metadata, beat intervals where applicable, ownership, scene state, and asset record agree. Preserve and reject unrecorded expected-path files; do not adopt, overwrite, or delete them. Generate only scenes with no valid recorded output and no existing file. Reverify the entire scene set and duration consistency before advancing to `RENDERING_SCENES`. During Step 7F.8, render each validated scene in order using freshly verified `actual_duration`, pass its measured beat intervals when present, preserve serialized CARRY/RESET, commit its VIDEO asset with `RENDERED`, and advance only after all outputs reverify. The output is an intermediate silent clip at the canonical path in `DATA_CONTRACTS.md`; the existing Manim `low_quality` profile is temporary for this step and is not an approved final-output profile. Do not rerun or overwrite verified preview/audio/scene outputs. File publication and database commit are not atomic; preserve orphan files after uncertain or failed persistence. A plan-less stale `PLANNING` claim may be requeued once only after exclusive per-job OS-lock acquisition proves the prior owner is gone; GenerationJob.planning_recovery_count is the durable 0/1 limit and is incremented atomically with requeue. Missing owner-sidecar metadata or lock-directory deletion cannot reset the count; corrupt owner metadata fails recovery closed. Recovery does not use elapsed-time guessing. Other supported active checkpoints may be resumed by a later worker invocation. Duplicate POSTs preserve the 409 response and may re-dispatch any active job; a live owner makes the duplicate a bounded no-op. On Windows the lock wait is at most three seconds. Lock/status failures without established ownership preserve the job. Handled `FAILED` jobs are not automatically retried and no durable scheduler is introduced. Neither preview nor rendered-scene status implies a playable final video. Do not add `PLAN_READY`. `COMPLETED` requires a final MP4 that exists and passes validation.

---

40. Background Task Database Rule

FastAPI "BackgroundTasks" must not reuse a request-scoped database session after the request has completed.

The background job must create and manage its own database session.

The job must:

open its own DB session
↓
execute job
↓
commit/rollback as appropriate
↓
close session

No request-scoped session may leak into background execution.

---

41. Filesystem Rule

Generated media uses:

generated/students/{student_id}/lessons/{lesson_id}/

The canonical structure is:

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
              scene_000001.mp4
              scene_000001.wav
              scene_000001.srt
          final_video.mp4

Python constructs all filesystem paths.

Gemini must never provide arbitrary output paths.

Do not allow path traversal from AI output or client input.

Absolute filesystem paths must not be exposed through the API.

API responses use project-relative paths where a path is required.

---

42. Database/File Separation Rule

Database stores:

state
metadata
relationships
progress
knowledge
assessment state
job status
asset metadata

Filesystem stores:

lesson JSON
video plan JSON
audio
video
subtitles
final MP4

Do not store large audio/video binaries directly in SQLite.

The database may store the relative path and metadata of generated files.

---

43. Generated Asset Rule

Generated asset types are:

AUDIO
VIDEO
SUBTITLE
IMAGE
FINAL_VIDEO

Rules:

AUDIO    → scene_id required
VIDEO    → scene_id required
SUBTITLE → scene_id required
IMAGE    → scene_id optional
FINAL_VIDEO → scene_id must be NULL

"file_size" is stored in bytes.

---

44. API Rule

Routers must be thin.

A router should generally:

receive request
 ↓
validate request
 ↓
get authenticated student
 ↓
get DB session
 ↓
call service
 ↓
return response

Routers must not contain:

- educational reasoning
- mastery formulas
- Gemini prompts
- Manim rendering logic
- FFmpeg commands
- direct database business logic

---

45. Service Rule

Services orchestrate application behavior.

Services may call:

- repositories
- AI modules
- knowledge modules
- video modules
- assessment modules
- utilities

Services must not contain HTTP-specific behavior.

Services are responsible for coordinating transactions and application workflows.

---

46. Repository Rule

Repositories handle persistence and query behavior.

Repositories may:

- create records
- update records
- retrieve records
- query records
- delete records only where the contract permits it

Repositories must not:

- call Gemini
- generate educational content
- render Manim
- execute FFmpeg
- calculate HTTP responses
- contain route logic

---

47. AI Client Rule

"gemini_client.py" handles Gemini API interaction.

Educational prompting belongs in:

lesson_generator.py
video_planner.py
question_generator.py

The Gemini client must not contain application-specific database logic.

It should provide the low-level interaction required by the higher-level AI modules.

---

48. Error Response Rule

All API errors use the documented structure:

{
  "success": false,
  "data": null,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message."
  }
}

Successful responses use:

{
  "success": true,
  "data": {},
  "error": null
}

Do not invent inconsistent response envelopes.

Use documented error codes.

Do not expose internal stack traces to clients.

---

49. No Hidden Global State

Do not use global mutable state for:

- database sessions
- student identity
- lesson state
- visual rendering state shared across plan invocations or Manim Scene instances
- video state
- mastery state
- active jobs

Application configuration may be centralized through:

get_settings()

Configuration is not a substitute for runtime application state.

---

50. No Hardcoded Student/Course/Topic Logic

Never write:

if student_id == "STU_000001":
    ...

or:

if course == "Data Structures":
    ...

or:

if topic == "Binary Search":
    ...

Curriculum and student state belong in the database.

Generic visual behavior must come from the validated visual plan.

---

51. Learning Path Rule

V1 uses predefined curriculum data.

Learning paths are database entities.

Do not hardcode the complete learning path inside Python conditionals.

Personalized learning paths may exist according to the database/API contracts.

Do not create an undocumented curriculum-generation mechanism.

The default global curriculum is initialized by `initialize_default_curriculum(db: Session) -> None` during application initialization after schema creation. The operation uses stable database identities, is deterministic and idempotent, preserves curriculum sequence numbers, participates in the caller's transaction, and never commits independently or calls Gemini. It creates only global curriculum lessons with NULL generated-content fields.

Do not add `POST /lessons/create` or another lesson-creation route. `POST /lessons/generate` remains the only lesson-generation route and must not be bypassed; it is the student-owned, AI-backed generation flow.

---

52. Progress Rule

Lesson progress is persisted through:

lesson_progress

Canonical progress ID:

PRG_000001

Progress statuses:

NOT_STARTED
IN_PROGRESS
COMPLETED

Progress percentage is:

0–100

Video watching alone does not update knowledge mastery.

Progress must be derived from persisted, student-owned evidence. A lesson counts as complete only after a completed assessment attempt; a video job counts only after its COMPLETED final-validation state. A playback-ended signal is stored only when such a completed video job exists. The progress API may project a NOT_STARTED response without creating a database row. Never count failed or in-progress video jobs or assessment attempts as completed, never trust a client-supplied status/percentage, and never treat video viewing as mastery evidence. Exact projections and routes are defined in DATA_CONTRACTS.md Section 33 and API_CONTRACTS.md Section 10.

Progress and knowledge are separate concepts.

---

53. Learning History Rule

Learning history is append-only.

The implementation must not silently rewrite historical events to represent a new state.

Documented event types include:

LESSON_CREATED
LESSON_COMPLETED
VIDEO_STARTED
VIDEO_COMPLETED
ASSESSMENT_STARTED
ASSESSMENT_ATTEMPT_COMPLETED
KNOWLEDGE_UPDATED
RECOMMENDATION_CREATED
RECOMMENDATION_COMPLETED

History records reference the relevant entity through the documented entity fields.

History retrieval is a read-only, authenticated projection of the current student's persisted `learning_history` rows. It must not synthesize events from failed/incomplete work or expose another student's rows. Paginated ordering and the response envelope are defined by API_CONTRACTS.md Section 16.

---

54. Lesson Failure Rule

A lesson-generation failure must not be represented as a successfully generated lesson.

The lesson status must remain or become:

FAILED

when the lesson-generation workflow fails after the lesson record has been created.

The API must return the documented error structure.

A failed lesson must not be treated as a valid completed/generated lesson.

---

55. Video Failure Rule

Any unrecoverable failure in:

planning
validation
TTS
Manim
subtitles
synchronization
FFmpeg
final validation

must cause the relevant video scene/job to enter:

FAILED

where applicable.

A failed video job must never be reported as:

COMPLETED

No partial output may be represented as a valid final video.

---

56. No Silent Fallback Rule

Do not silently replace:

- Manim with another renderer
- FFmpeg with another assembler
- Gemini with hardcoded educational content
- TTS with an undocumented provider
- SQLite with another database
- session authentication with JWT
- real rendering with mocked rendering in production workflow

If a required dependency is unavailable:

STOP
report the dependency failure

Do not silently redesign the system.

---

57. Logging Rule

Important operations must log:

- generation-job transitions
- Gemini failures
- Groq fallback failures
- schema validation failures
- semantic validation failures
- rendering failures
- TTS failures
- subtitle failures
- synchronization failures
- FFmpeg failures
- final-video validation failures
- database failures

Logs must never expose:

- plaintext passwords
- password hashes
- API keys
- session secrets
- other sensitive authentication material

Gemini credentials (`GEMINI_API_KEY`, `GEMINI_API_KEY_2`, and `GEMINI_API_KEY_3`) and Groq credentials (`GROQ_API_KEY` through `GROQ_API_KEY_5`) are configured only through server-side environment/project-root `.env` configuration. Never hardcode a key in source, tests, reports, or frontend configuration. Preserve `MODULES.md` routing: lesson generation and assessment question generation use one Gemini fallback only for eligible provider/transport failures or task-output validation failures. Video planning tries unique nonblank Groq slots first, then its eligible Gemini fallback, then its deterministic validated internal planner; its HTTP 400 `json_validate_failed` provider response is treated as invalid generated JSON and is eligible for Gemini without repeating the rejected request. Other permanent Groq errors do not trigger Gemini; the internal video planner may still be used when lesson source material is sufficient. Database errors and unrelated application exceptions must not be swallowed as content fallback. Keep both external providers subject to the same task-specific validator and the internal planner subject to that validator too. Groq retries and key failover are bounded; respect Retry-After, do not repeat permanent authentication failures with the same key, and do not rotate for account-wide, model-wide, rate-limit, or invalid-request restrictions. Do not classify schema or semantic validation as transport errors. Duplicate values are attempted once. Never mutate shared credentials or expose raw provider response details. Diagnostics may record non-secret model identifiers, safe status/category, safe request IDs, and failover outcome, but never credentials, authorization headers, sensitive request content, or environment dumps. Multiple keys/providers do not guarantee additional quota or availability.

Video-planner diagnostics are internal worker logs and durable generated-root JSONL records; never add them to `GenerationJob`, student-facing status responses, or error envelopes. Keep records to the existing explicit allowlist: job ID, timestamp, provider attempt, bounded HTTP status, sanitized category/code/message, safe request ID, fixed failure-stage enum, retryable flag, fallback-attempted flag, and (for proposal validation only) at most 20 stable rule codes with sanitized contract field paths and numeric scene/operation indexes. Never copy validator messages or provider-supplied values into diagnostics. Distinguish provider request rejection from successful-response JSON parsing, canonical proposal validation, and internal-plan validation. Use typed provider metadata already captured by the client; do not log full prompts, lesson content, student notes, authorization headers, raw response bodies, or unfiltered exceptions. Keep the public job error code and API envelope unchanged.

---

58. Testing Rule

Each module must have tests appropriate to its responsibility.

At minimum:

database initialization
ID generation
schema validation
authentication
ownership checks
lesson generation
concept normalization
concept mapping
mastery calculation
confidence calculation
recommendation generation
video-plan validation
scene validation
visual primitive validation
TTS output
Manim rendering
subtitle generation
synchronization
FFmpeg assembly
final video validation
API routes

Tests must verify documented behavior rather than undocumented implementation details.

---

59. Real Pipeline Test

The final video pipeline must eventually be tested using real:

Gemini
TTS
Manim
subtitle generation
FFmpeg

Normal automated tests must remain deterministic and must not require network access, paid usage, or user credentials. Use mocks/fakes only to isolate the behavior under test and label that evidence as mocked. A separate, explicitly opt-in real Gemini planner smoke test is required; it is never part of the normal suite and must use the existing configured Gemini client. The smoke test must capture the client's parsed provider payload, run the canonical validator, save reviewable artifacts, and record non-secret model/configuration metadata and sanitized outcomes as specified in `VIDEO_QUALITY_SPECIFICATION.md`. It must never save or log keys, authorization headers, or environment dumps.

A mocked pipeline alone is insufficient evidence of real provider or media behavior. The complete video pipeline must eventually be verified using real Gemini, TTS, Manim, subtitle generation, and FFmpeg.

At least one real end-to-end test must demonstrate:

lesson
 ↓
video plan
 ↓
validated scenes
 ↓
actual TTS
 ↓
actual Manim
 ↓
subtitles
 ↓
synchronization
 ↓
FFmpeg
 ↓
valid final MP4

---

60. Dependency Verification

Before generating a module, verify:

required dependency exists
required contract exists
required function signature exists
required database model exists
required schema exists
required producer exists
required consumer exists

Do not create undocumented substitutes.

If a required dependency is missing from the frozen architecture:

STOP

and request/document the architectural decision.

---

61. Module Responsibility Rule

Each module must implement only its documented responsibility.

Examples:

gemini_client.py
→ Gemini API communication

lesson_generator.py
→ educational lesson generation

video_planner.py
→ generic video-plan generation

scene_validator.py
→ video-plan/scene validation

visual_primitives.py
→ approved visual primitive definitions/validation

scene_renderer.py
→ Manim rendering

tts_engine.py
→ narration audio generation

subtitle_generator.py
→ subtitle generation

synchronizer.py
→ actual timeline synchronization

ffmpeg_assembler.py
→ final video assembly

mastery_engine.py
→ mastery calculation

concept_graph.py
→ prerequisite/relationship traversal

recommendation_engine.py
→ recommendation logic

Do not move responsibilities between modules without revising the module contract.

---

62. Required Core Function Contracts

The following public functions must use the contracts defined by "MODULES.md".

Core examples include:

get_settings() -> Settings

get_engine() -> Engine

get_db_session() -> Session

init_database() -> None

generate_structured_content(prompt, response_schema) -> dict

generate_lesson_content(...) -> dict

create_lesson(...) -> Lesson

create_video_generation_job(...) -> GenerationJob

resolve_video_job_input(db: Session, generation_job_id: str) -> ResolvedVideoInput

get_video_status(...) -> dict

create_video_plan(lesson: dict, *, student_id: str, lesson_id: str) -> dict

validate_video_plan(...) -> dict

render_scene(scene: dict, output_path: str, duration: float, *, initial_visual_state: dict[str, dict], beat_timing: list[dict] | None = None, visual_style: str = "CLEAN_EDITORIAL", pacing_preset: str = "BALANCED") -> tuple[str, dict[str, dict]]

For scene rendering, `initial_visual_state` and the returned outgoing state use the transient definition in `DATA_CONTRACTS.md` Section 19.1.1. The first scene starts empty; the per-plan caller supplies only state returned by the prior successful scene render. Every call reconstructs objects in a fresh Manim Scene; carried objects are already visible and do not replay entrance animation solely due to reconstruction. Do not share Manim objects or mutable state between scenes or plans. `visual_style` and `pacing_preset` are closed trusted selections; a visual beat animates for its selected fraction and holds its state to the measured boundary. This does not retime narration. On failure, return no successful path/state result, do not advance state, and clean partial output where safely possible. Reject unsupported input rather than omitting it. These rules do not change the canonical beat or scene fields.

generate_audio(...) -> dict

generate_subtitles(...) -> str

synchronize_scene(...) -> dict

assemble_video(...) -> str

run_video_generation_job(generation_job_id: str) -> None

generate_assessment_questions(...) -> list[dict]

evaluate_attempt(...) -> dict

get_prerequisites(...) -> list

find_missing_prerequisites(...) -> list

calculate_mastery(...) -> float

get_mastery_status(...) -> str

generate_recommendations(...) -> list

update_knowledge_from_evidence(db, student_id, concept_id, evidence_score, observation_count, correct_count, source) -> Knowledge

get_student_knowledge(...) -> list

get_student_recommendations(db, student_id) -> dict

complete_recommendation(db, student_id, recommendation_id) -> dict

get_lesson_progress(...) -> LessonProgress

update_lesson_progress(...) -> LessonProgress

get_student_dashboard(db, student_id) -> dict

The complete authoritative function list and signatures are defined by "MODULES.md".

If a required signature is missing or conflicts with another frozen document:

STOP

Do not invent a replacement signature.

---

63. No Unnecessary Abstraction

Do not create:

- generic factory systems
- plugin frameworks
- excessive interfaces
- dependency-injection frameworks
- unused base classes
- unnecessary service layers
- undocumented adapter layers
- speculative extension systems

Keep V1 understandable.

Use the simplest implementation that satisfies the frozen contracts.

---

64. No Silent Compatibility Layers

Do not create compatibility aliases such as:

old_function = new_function

or:

VSC = SCN

or:

LEARN_PREREQUISITE = PREREQUISITE

unless explicitly required by the frozen documentation.

Obsolete names must be removed rather than silently supported.

If a name is wrong:

STOP
↓
fix source-of-truth documentation
↓
propagate change
↓
continue

---

65. Contract Naming Rule

The following names are canonical and must not be replaced with old aliases:

SCN_
PRG_
VPL_
VIDEO
PREREQUISITE
GENERATED
READY
IN_PROGRESS
COMPLETED
VALIDATED
FAILED

Do not introduce alternate spellings or historical aliases.

---

66. API/Service Separation

HTTP concepts belong to the API layer.

Application behavior belongs to services.

Persistence belongs to repositories.

Educational intelligence belongs to AI modules.

Knowledge calculations belong to knowledge modules.

Video execution belongs to video modules.

Therefore:

API
 ↓
Services
 ↓
Repositories / AI / Knowledge / Video
 ↓
Utilities / Database

Lower-level modules must not import higher-level API routers merely to obtain convenience behavior.

---

67. Transaction Rule

Database changes belonging to one application operation must be committed consistently.

On an unrecoverable database failure:

rollback

where appropriate.

Do not leave partially committed application state that contradicts the documented workflow.

Background jobs must handle their own transaction boundaries.

---

68. Filesystem Safety Rule

All generated paths must remain under the configured/generated WH output directory.

Reject:

../
absolute external paths
drive escapes
arbitrary user-selected output directories

Gemini-generated strings must never be interpreted as filesystem paths.

The application itself constructs filenames and directories from canonical IDs.

---

69. API Path Rule

API routes must exactly follow "API_CONTRACTS.md".

Do not:

- rename routes
- add undocumented aliases
- change HTTP methods
- change path parameters
- change response structures
- expose correct answers before assessment submission
- expose absolute filesystem paths

If an API route is missing from the module implementation:

implement the documented route

Do not invent a replacement route.

---

70. Security Rule

At minimum:

- passwords must never be stored plaintext
- authentication must use the frozen password-hashing contract
- passwords must never appear in logs
- API keys must never appear in logs
- session secrets must not be exposed
- student ownership must be enforced
- client input must be validated
- lesson-provider output must be validated
- filesystem paths must be controlled by Python
- arbitrary code execution is forbidden

Security behavior must not contradict the architecture.

---

71. Code Generation Order

The coding agent must implement in this order.

Phase 1 — Foundation

config
database
models
repositories
IDs
files
JSON utilities
validators
authentication foundation

Phase 2 — Schemas

common
auth
lesson
video
assessment
knowledge
dashboard

Phase 3 — AI

Gemini client
lesson generator

Phase 4 — Knowledge

concept graph
mastery engine
recommendation engine

Phase 5 — Video Planning and Scene Persistence

video planner
scene validation
canonical ID and sequence assignment
atomic video-plan and scene persistence

Planning input uses validated student lesson content and its stored level, or the explicitly requested level and matching validated entry in the version-controlled `data/global_lesson_content.json` source for a global curriculum lesson. The global source schema and input-snapshot rules are canonical in `DATA_CONTRACTS.md`. The planning stage runs inside the existing job-ID-only worker: it claims a QUEUED job, recovers and validates persisted lesson input, calls the planner/validator, then commits the plan, scenes, job link, and RENDERING_SCENE_PREVIEWS transition atomically. The worker renders silent previews from those persisted rows at `target_duration`, probes and persists separate VIDEO assets, and advances to SCENES_RENDERED only after every required asset is verified. The same bounded invocation rechecks previews, runs the Windows SAPI audio stage while the job remains GENERATING_AUDIO, persists/reuses plan-scoped AUDIO assets with measured scene durations, and advances to RENDERING_SCENES only after all audio records and files pass validation. It continues with Step 7F.8 audio-duration scene rendering and advances to GENERATING_SUBTITLES only after the complete output set is verified. Step 7F.9 then generates or verifies per-scene SRT assets from persisted narration and freshly verified actual audio duration, and advances to ASSEMBLING only after the entire subtitle set is verified. At ASSEMBLING, Step 7F.10 verifies every ordered VIDEO/AUDIO/SUBTITLE pairing and atomically records `VideoScene.status = SYNCHRONIZED`. Step 7F.11 then assembles the verified inputs, burns subtitles, normalizes to the approved final profile, and persists or reuses the matching lesson-level `FINAL_VIDEO` asset without overwriting unrecorded output. Step 7F.12 freshly validates that same plan-owned output, the ordered source media/SRT set, required stream profile, duration bound, and complete decode; it performs the compare-and-set completion only after all checks pass. Both assembly and validation occur in ASSEMBLING. The API registers the job-ID-only worker through FastAPI `BackgroundTasks` after commit. Duplicate POSTs retain the 409 response and may re-dispatch any active job; the per-job local lock and atomic queued claim serialize execution. A live owner makes the duplicate a bounded no-op, and Windows lock contention waits at most three seconds. BackgroundTasks is in-process and non-durable, and FAILED jobs are not automatically retried. Never infer level from title or topic. Scene operations, emphasis, transitions, IDs, parameters, and validation must follow `DATA_CONTRACTS.md` Sections 17–19 exactly. They are declarative JSON and must never execute arbitrary Python or Manim code.

For `POINTER`, `ARROW`, and persistent `HIGHLIGHT`, enforce the canonical live-target dependency at the exact operation position. Reject removal of a target while a live primitive depends on it. Reject a `CARRY` list that is not transitively dependency-closed, including any omitted target of a carried primitive; never expand the list automatically. `RESET` clears all scene-level state without dependency-closure checks. Internal TREE, GRAPH, and FLOWCHART IDs are local to their own primitive definitions. An object recreated after disappearing at a boundary uses a new plan-scoped ID. Follow `DATA_CONTRACTS.md` Sections 18–19.1 as the sole source of these rules.
internal planning service and contract tests; no planning-only job or public route

Phase 6 — Video Rendering

TTS
scene renderer
subtitle generator
synchronizer
FFmpeg assembler
final MP4 validation

Phase 7 — Assessment

question generator
evaluator

Phase 8 — Remaining Services

auth
lesson
assessment
knowledge
recommendation
progress
dashboard

Phase 9 — Remaining API

dependencies
non-video routers

Phase 10 — Application

main.py

The Phase 5 and Phase 6 video milestones include their relevant video-service, generation-job, API-router, application-registration, and tests. The later service/API phases cover remaining non-video modules; Phase 6 extends the same worker for rendering rather than introducing another job system.

Do not skip a dependency phase merely because a later module appears easier to implement.

---

72. Implementation Completeness Test

Before declaring a phase complete, ask:

«If all Python files from that phase were deleted, could the frozen documents reconstruct the required implementation without making a new architectural decision?»

If:

YES

continue.

If:

NO

then:

STOP
↓
identify the missing contract
↓
update the relevant documentation
↓
reconcile every affected document
↓
only then continue coding

---

73. Cross-Document Consistency Rule

The following documents are treated as one interconnected specification:

ARCHITECTURE.md
DATABASE_SCHEMA.md
KNOWLEDGE_GRAPH.md
DATA_CONTRACTS.md
API_CONTRACTS.md
MODULES.md
AI_CODE_GENERATION_RULES.md

A change to one document must be checked against all affected documents.

Examples:

If a database column changes:

DATABASE_SCHEMA
↓
DATA_CONTRACTS
↓
API_CONTRACTS
↓
MODULES
↓
AI_CODE_GENERATION_RULES

must be checked.

If a status changes:

DATABASE_SCHEMA
DATA_CONTRACTS
API_CONTRACTS
MODULES
AI_CODE_GENERATION_RULES

must be checked.

If an ID prefix changes:

DATABASE_SCHEMA
DATA_CONTRACTS
API_CONTRACTS
MODULES
AI_CODE_GENERATION_RULES

must be checked.

If a video-scene field changes:

ARCHITECTURE
DATABASE_SCHEMA
DATA_CONTRACTS
MODULES
AI_CODE_GENERATION_RULES

must be checked.

No document may be treated as an isolated specification.

---

74. Frozen Canonical Status Summary

The implementation must use the following canonical statuses.

Lesson

GENERATED
FAILED

Learning Path

PREDEFINED
PERSONALIZED
AI_GENERATED

Lesson Progress

NOT_STARTED
IN_PROGRESS
COMPLETED

Video Plan

PLANNED
VALIDATED
FAILED

Video Scene

PLANNED
VALIDATED
AUDIO_GENERATED
RENDERED
SYNCHRONIZED
FAILED

Generation Job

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

Assessment

READY
COMPLETED

Assessment Attempt

IN_PROGRESS
COMPLETED

Recommendation

PENDING
COMPLETED

Knowledge

UNKNOWN
WEAK
DEVELOPING
STRONG
MASTERED

Do not introduce undocumented synonyms.

---

75. Frozen Canonical Assessment Rules

V1:

exactly 5 questions per generated assessment

Each question:

exactly one authoritative concept_id

Supported types:

MCQ
FILL_BLANK
SHORT_ANSWER
CODE_OUTPUT

Assessment evidence does not distribute one question's marks among multiple concepts.

Video watching does not create mastery evidence.

Mastery is updated from evaluated assessment evidence.

---

76. Frozen Canonical Video Rules

Future video implementation and tests must also satisfy [VIDEO_QUALITY_SPECIFICATION.md](VIDEO_QUALITY_SPECIFICATION.md), which supplements these rules without changing canonical scene fields, primitive names, media tools, statuses, IDs, or worker signatures.

The V1 video system must:

use Gemini for planning
use validated structured scene instructions
use approved generic visual primitives
use pyttsx3/SAPI for narration
use actual narration duration
use Manim for visual rendering
use subtitles
synchronize actual media duration
use FFmpeg for final assembly
validate final MP4

The system must not:

execute Gemini-generated Python
use threads_json_video.py as a dependency
use topic-specific renderer branches
replace Manim
replace FFmpeg
mark invalid output as completed

---

77. Final Rule

The coding AI is an implementation engine.

It must not become the architect.

The frozen documents define:

WHAT exists
WHY it exists
WHERE it exists
WHAT it accepts
WHAT it returns
WHO owns it
WHAT it depends on
WHAT it may change
WHAT it must never change

Python implementation must follow those decisions exactly.

If implementation requires a new architectural decision:

STOP.

Do not guess.

Do not silently simplify.

Do not create a compatibility layer.

Do not create an undocumented feature.

Update and reconcile the frozen documents first.

Only then code.
