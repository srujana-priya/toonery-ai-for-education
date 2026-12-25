WH — Knowledge Graph and Adaptive Intelligence

1. Purpose

WH uses a relational representation of a knowledge graph in SQLite.

V1 does NOT use Neo4j or a graph database.

The knowledge system contains:

GLOBAL CONCEPT GRAPH
        +
STUDENT KNOWLEDGE
        +
LEARNING HISTORY

---

2. Global Concept Graph

The global graph consists of:

concepts
concept_relationships

Each concept is a canonical learning unit.

Example:

Array
  |
  +---- PART_OF ----> Data Structures
  |
  +---- RELATED_TO -> Searching
  |
  +---- PREREQUISITE_OF -> Binary Search

---

3. Canonical Concepts

Concepts are stored in:

concepts

Each concept has:

concept_id
name
description
difficulty

`difficulty` is a required string describing intrinsic concept complexity. Its allowed values are `FOUNDATIONAL`, `INTERMEDIATE`, and `ADVANCED`. It is distinct from lesson learning level and lesson-concept mapping `importance`; it must not be inferred from either.

Concept names are unique.

Before creating a concept, Python performs normalized-name matching.

Normalization:

trim whitespace
lowercase
collapse repeated whitespace

Example:

" Binary Search "
"binary search"
"Binary   Search"

all normalize to:

binary search

If a matching concept exists, the existing concept is reused.

Reuse preserves all existing concept fields, including `difficulty`; new lesson-provider output must not overwrite the stored value.

If no matching concept exists, Python creates a new canonical concept.

Curriculum personalization stores lesson-specific concept mappings on the private student-owned derivative, reusing normalized canonical Concept rows. It does not alter the shared curriculum lesson or duplicate the global concept graph. Assessment and mastery evidence remains tied to the derivative's lesson/attempt and authenticated student; only curriculum progress projection uses a validated derivative-to-source relationship. Opening a lesson or generating theory alone creates no mastery evidence.

The lesson provider must provide `difficulty` for every proposed concept. Python validates that it is one of the allowed values before persistence. Missing or invalid difficulty fails generation safely without partial persistence.

Gemini does not directly create database rows.

---

4. Concept Relationships

Stored in:

concept_relationships

Allowed relationship types:

PREREQUISITE_OF
REQUIRES
PART_OF
RELATED_TO

Meaning:

PREREQUISITE_OF

A PREREQUISITE_OF B

means concept A should normally be understood before B.

REQUIRES

A REQUIRES B

means understanding A requires B.

PART_OF

A PART_OF B

means A belongs to the broader concept B.

RELATED_TO

Indicates a useful conceptual relationship without prerequisite semantics.

---

5. Relationship Direction

Relationships are directed.

Example:

Arrays
   |
   +---- PREREQUISITE_OF ----> Binary Search

The database stores:

from_concept_id = Arrays
to_concept_id   = Binary Search
relationship_type = PREREQUISITE_OF

---

6. Student Knowledge

Student-specific knowledge is stored in:

knowledge

One row exists per:

student_id + concept_id

Therefore:

(student_id, concept_id)

is unique.

Example:

STU_000001 + CON_000004

represents one student's knowledge of one concept.

---

7. Mastery

Mastery is:

0.00 - 1.00

Statuses:

0.00 - 0.24  UNKNOWN
0.25 - 0.49  WEAK
0.50 - 0.74  DEVELOPING
0.75 - 0.89  STRONG
0.90 - 1.00  MASTERED

---

8. Mastery Update

When new evidence is available:

new_mastery =
    old_mastery * 0.4
    +
    evidence_score * 0.6

Example:

old_mastery = 0.40
evidence = 0.80

new_mastery =
0.40 * 0.4 + 0.80 * 0.6
= 0.64

Python performs this calculation.

Gemini cannot directly modify mastery.

---

9. Assessment Evidence

Assessment answers provide learning evidence.

Successful assessment submission applies evaluated concept-linked evidence to Knowledge in the same transaction as answer/result/status and history persistence. The existing assessment evaluator remains the only scoring authority. Recommendation reconciliation is a separate authenticated service operation, not part of assessment submission.

For each concept:

evidence_score =
earned marks associated with concept
/
available marks associated with concept

If one question belongs to one concept:

all question marks → that concept

Every assessment question has exactly one authoritative `assessment_questions.concept_id`. All marks from an evaluated question belong entirely to that concept. V1 never splits a question's marks or evidence across concepts.

For each concept, only questions whose authoritative `concept_id` equals that concept contribute:

evidence_score = earned marks for the concept / available marks for the concept

---

10. Confidence

"confidence_score" represents how much assessment evidence has accumulated for the student's current knowledge estimate.

V1 uses:

confidence_score =
min(1.0, total_concept_assessment_observations / 5.0)

`total_concept_assessment_observations` is the cumulative number of evaluated assessment questions associated with the concept. Each evaluated question contributes one observation.
This cumulative count is stored as `knowledge.attempt_count` and is incremented by each evidence update's `observation_count`.

Therefore:

0 observations → 0.00
1 observation  → 0.20
2 observations → 0.40
3 observations → 0.60
4 observations → 0.80
5+ observations → 1.00

This is independent of mastery.

A student can therefore have:

mastery = 0.80
confidence = 0.20

meaning:

«Current evidence suggests strong performance, but there has not yet been enough repeated assessment evidence to have high confidence.»

---

11. Attempt and Correct Counts

For each knowledge record:

attempt_count
correct_count

are updated from evaluated assessment answers mapped to that concept.

Each evaluated question contributes one attempt to its sole authoritative concept. `correct_count` increases only for correctly answered questions.

An answer contributes one attempt.

An answer with:

is_correct = TRUE

contributes one correct count.

---

12. Video Evidence

Watching a video does NOT automatically increase mastery.

Video completion can update:

learning_history
lesson_progress

but not mastery.

Mastery requires learning evidence such as assessment performance.

---

13. Lesson Concepts

Lessons connect to concepts through:

lesson_concepts

Each lesson-concept relationship has:

importance

range:

0.0 - 1.0

Example:

Binary Search lesson

Binary Search       1.00
Search Space         0.80
Logarithmic Growth   0.70
Arrays               0.40

---

14. Assessment Questions

Every assessment question has exactly one primary:

concept_id

This creates a direct mapping:

Question
   |
   v
Concept
   |
   v
Student Knowledge

Every assessment question has exactly one concept. The database's `assessment_questions.concept_id` is authoritative for evidence attribution; lesson/concept context does not redistribute question marks.

---

15. Knowledge Update Flow

Student submits complete attempt
        |
        v
Assessment evaluator
        |
        v
Evaluate answers
        |
        v
Calculate concept evidence from each persisted question's one concept_id
        |
        v
knowledge_service
        |
        v
mastery_engine
        |
        v
Update knowledge row
        |
        v
Create KNOWLEDGE_UPDATED history event

The attempt-status recheck occurs inside the serialized write transaction. Re-submitting a completed attempt is rejected, so its evidence is not applied a second time. All affected Knowledge rows and history events roll back with the assessment result if any persistence step fails. Repeated, separately numbered completed attempts are new evidence and are retained.

Assessment submission atomically updates Knowledge and appends `KNOWLEDGE_UPDATED` history events. The deterministic recommendation engine consumes those persisted records separately; it does not run in or alter the assessment transaction. The actual candidate and persistence rules are canonical in `DATA_CONTRACTS.md` Section 32.

---

16. Prerequisite Traversal

Given:

target concept

Python traverses:

PREREQUISITE_OF
REQUIRES

relationships to find prerequisite concepts.

The traversal is performed by Python/database queries.

Gemini does not perform authoritative graph traversal.

---

17. Missing Prerequisite

A prerequisite is considered missing when:

mastery_score < 0.50

Therefore:

UNKNOWN
WEAK

concepts are considered insufficient prerequisites.

DEVELOPING
STRONG
MASTERED

are considered sufficiently developed for V1 recommendation purposes.

---

18. Recommendation Logic

When a student performs poorly:

Assessment
    |
    v
Weak Concept
    |
    v
Prerequisite Search
    |
    +---- missing prerequisite
    |          |
    |          v
    |     PREREQUISITE recommendation
    |
    +---- no missing prerequisite
               |
               v
          REVIEW / REMEDIAL

Recommendations are stored in:

recommendations

---

19. Recommendation Types

Allowed:

PREREQUISITE
REMEDIAL
NEXT_LESSON
REVIEW

Statuses:

PENDING
COMPLETED

---

20. Recommendation Priority

Priority is an integer.

1 = highest
2 = high
3 = normal
4 = low
5 = lowest

The recommendation engine generates the priority according to:

1. prerequisite weakness,
2. concept weakness,
3. lesson relevance,
4. recency.

Python owns this rule.

Gemini may provide educational suggestions but cannot override the final priority.

---

21. Duplicate Recommendations

The recommendation engine should not create another identical pending recommendation for the same:

student_id
recommendation_type
concept_id
lesson_id

If the same recommendation already exists with:

status = PENDING

the existing recommendation is reused.

---

22. Adaptive Learning

V1 adaptive learning does not dynamically rewrite the entire curriculum.

Instead it operates at the lesson/recommendation level.

Example:

Student wants Binary Search
        |
        v
Check prerequisite knowledge
        |
        +---- Arrays = MASTERED
        |
        +---- Search Space = WEAK
                    |
                    v
             Recommend review
                    |
                    v
             Student learns
                    |
                    v
              New assessment
                    |
                    v
             Knowledge update
                    |
                    v
             Binary Search

---

23. Learning History

All important learning events are stored in:

learning_history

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

It is not used as a replacement for the current "knowledge" state.

The authenticated learning-history API reads only a student's own events, newest first, using bounded pagination. Assessment result details are taken from the persisted completion event. Progress is a separate projection of persisted assessment/video activity and does not change mastery; only completed assessment evidence updates Knowledge.

---

24. Dashboard Source of Truth

Dashboard values are calculated from:

students
lessons
lesson_progress
assessments
assessment_attempts
knowledge
recommendations
learning_history

There is no enrollment table. Shared active curriculum and student-owned paths are displayed as available learning paths, not enrollments. Path/course completion uses required `LearningPathItem` rows and completed assessment attempts; the overall progress block retains the Progress Service's accessible-lesson denominator. Recommendation GET reconciliation may persist recommendation rows and their corresponding history events, but dashboard reads do not create progress or Knowledge evidence. See `DATA_CONTRACTS.md` Section 41 and `API_CONTRACTS.md` Sections 14–15 for exact formulas and response shape.

The dashboard MUST NOT invent values.

Example:

Strong concepts

comes from knowledge records where:

status = STRONG

and not from Gemini's opinion.

---

25. Gemini Boundary

Gemini may:

- explain concepts,
- generate lesson content,
- identify concepts,
- suggest conceptual relationships,
- generate questions,
- evaluate semantic answers,
- generate remedial educational content.

Gemini may NOT:

- directly update knowledge,
- decide final mastery,
- decide final status,
- write recommendations to the database,
- bypass prerequisite rules,
- modify graph structure without Python validation,
- generate IDs.

---

26. Knowledge Graph V1 Boundary

V1 intentionally does NOT implement:

- graph neural networks,
- embeddings-based knowledge graphs,
- Neo4j,
- probabilistic cognitive models,
- automated prerequisite discovery without validation,
- research-grade student modeling.

The V1 graph is:

relational
explicit
interpretable
deterministic

This makes the system easier to debug and demonstrate.

---

27. Cross-Document Consistency

The knowledge system must remain consistent with:

DATABASE_SCHEMA.md
DATA_CONTRACTS.md
API_CONTRACTS.md
MODULES.md
AI_CODE_GENERATION_RULES.md
ARCHITECTURE.md

The authoritative rule is:

Python
    =
business-rule authority

Gemini
    =
educational-intelligence provider

The database remains the source of truth for persisted student knowledge.

### 28. V1 Retrieval and No-Evidence Semantics

Authenticated `GET /students/{student_id}/knowledge`, `/knowledge/weak`, and `/knowledge/graph` return only the session student's records. The graph is assembled from global curriculum lessons, that student's own lessons, persisted lesson-concept mappings, and concept relationships whose two endpoints are in the accessible graph. Reads never create or repair graph records. Global structural lessons keep a null stored level; the assessment flow requires an explicit level.

A missing `(student_id, concept_id)` Knowledge row means **NO_EVIDENCE**. It is represented only in the graph response with null mastery/confidence and zero counts; it is not a persisted status. A completed attempt with poor or zero performance creates a Knowledge row (including status `UNKNOWN` at the bottom threshold), so no evidence and demonstrated poor performance remain distinct. The exact response node and edge schema is canonical in `DATA_CONTRACTS.md`.
