"""Persistence-only repository functions. Transactions remain service-owned."""
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session
from datetime import datetime
from backend.database.models import (Student, Course, LearningPath, LearningPathItem, Lesson, LessonConcept, Concept, ConceptRelationship, Knowledge, LessonProgress, VideoPlan, VideoScene, GenerationJob, GeneratedAsset, Assessment, AssessmentQuestion, AssessmentAttempt, AssessmentAnswer, Recommendation, LearningHistory)


def _create(db, item):
    db.add(item); db.flush(); return item

def _update(db, item):
    db.add(item); db.flush(); return item

def _one(db, model, key, value): return db.get(model, value)
def _all(db, stmt): return list(db.scalars(stmt).all())

def get_student(db: Session, student_id: str) -> Student | None: return db.get(Student, student_id)
def get_student_by_email(db: Session, email: str) -> Student | None: return db.scalar(select(Student).where(Student.email == email))
def create_student(db: Session, student: Student) -> Student: return _create(db, student)
def update_student_last_login(db: Session, student_id: str, last_login_at: datetime) -> Student:
    student = get_student(db, student_id)
    if student is None: raise LookupError(f"Student not found: {student_id}")
    student.last_login_at = last_login_at
    return _update(db, student)
def get_courses(db: Session) -> list[Course]: return _all(db, select(Course).where(Course.is_active.is_(True)).order_by(Course.title))
def get_course(db: Session, course_id: str) -> Course | None: return db.get(Course, course_id)
def get_default_course(db: Session) -> Course | None: return db.scalar(select(Course).where(Course.title == "Data Structures", Course.created_by.is_(None)).order_by(Course.course_id))
def create_course(db: Session, course: Course) -> Course: return _create(db, course)
def get_learning_paths_for_student(db: Session, student_id: str) -> list[LearningPath]: return _all(db, select(LearningPath).where((LearningPath.student_id == student_id) | (LearningPath.student_id.is_(None))).order_by(LearningPath.title))
def get_dashboard_path_rows(db: Session, student_id: str):
    """Return accessible path/course/item/lesson rows in one ordered query."""
    return db.execute(
        select(LearningPath, Course, LearningPathItem, Lesson)
        .join(Course, Course.course_id == LearningPath.course_id)
        .outerjoin(LearningPathItem, LearningPathItem.learning_path_id == LearningPath.learning_path_id)
        .outerjoin(Lesson, Lesson.lesson_id == LearningPathItem.lesson_id)
        .where(
            or_(
                LearningPath.student_id == student_id,
                and_(LearningPath.student_id.is_(None), LearningPath.path_type == "PREDEFINED", Course.is_active.is_(True)),
            ),
            or_(Lesson.lesson_id.is_(None), Lesson.student_id.is_(None), Lesson.student_id == student_id),
        )
        .order_by(Course.title, LearningPath.title, LearningPath.learning_path_id,
                  LearningPathItem.sequence_number, LearningPathItem.learning_path_item_id)
    ).all()
def get_learning_path(db: Session, learning_path_id: str) -> LearningPath | None: return db.get(LearningPath, learning_path_id)
def get_learning_path_items(db: Session, learning_path_id: str) -> list[LearningPathItem]: return _all(db, select(LearningPathItem).where(LearningPathItem.learning_path_id == learning_path_id).order_by(LearningPathItem.sequence_number))
def get_predefined_learning_path(db: Session, course_id: str, title: str) -> LearningPath | None: return db.scalar(select(LearningPath).where(LearningPath.course_id == course_id, LearningPath.title == title, LearningPath.student_id.is_(None), LearningPath.path_type == "PREDEFINED").order_by(LearningPath.learning_path_id))
def create_learning_path(db: Session, learning_path: LearningPath) -> LearningPath: return _create(db, learning_path)
def get_learning_path_item_by_sequence(db: Session, learning_path_id: str, sequence_number: int) -> LearningPathItem | None: return db.scalar(select(LearningPathItem).where(LearningPathItem.learning_path_id == learning_path_id, LearningPathItem.sequence_number == sequence_number))
def create_learning_path_item(db: Session, item: LearningPathItem) -> LearningPathItem: return _create(db, item)
def create_lesson(db: Session, lesson: Lesson) -> Lesson: return _create(db, lesson)
def get_lesson(db: Session, lesson_id: str) -> Lesson | None: return db.get(Lesson, lesson_id)
def get_curriculum_lesson(db: Session, learning_path_id: str, topic: str) -> Lesson | None: return db.scalar(select(Lesson).where(Lesson.learning_path_id == learning_path_id, Lesson.topic == topic, Lesson.student_id.is_(None)).order_by(Lesson.lesson_id))
def get_student_curriculum_derivative(db: Session, student_id: str, source_lesson_id: str, level: int) -> Lesson | None:
    return db.scalar(select(Lesson).where(
        Lesson.student_id == student_id,
        Lesson.source_curriculum_lesson_id == source_lesson_id,
        Lesson.level == level,
    ).order_by(Lesson.lesson_id))
def get_curriculum_derivatives(db: Session, student_id: str) -> list[Lesson]:
    return _all(db, select(Lesson).where(
        Lesson.student_id == student_id, Lesson.source_curriculum_lesson_id.is_not(None)
    ).order_by(Lesson.created_at, Lesson.lesson_id))
def get_student_lessons(db: Session, student_id: str) -> list[Lesson]: return _all(db, select(Lesson).where(Lesson.student_id == student_id).order_by(Lesson.created_at.desc()))
def update_lesson_status(db: Session, lesson_id: str, status: str) -> Lesson:
    item = db.get(Lesson, lesson_id)
    if item is None: raise LookupError(f"Lesson not found: {lesson_id}")
    item.status = status; return _update(db, item)
def get_concept_by_name(db: Session, normalized_name: str) -> Concept | None:
    """Find a concept by the canonical trim/lower/collapse-whitespace rule."""
    target = " ".join(normalized_name.strip().lower().split())
    concepts = _all(db, select(Concept).order_by(Concept.concept_id))
    return next(
        (concept for concept in concepts if " ".join(concept.name.strip().lower().split()) == target),
        None,
    )
def create_concept(db: Session, concept: Concept) -> Concept: return _create(db, concept)
def get_concept(db: Session, concept_id: str) -> Concept | None: return db.get(Concept, concept_id)
def create_lesson_concept(db: Session, lesson_concept: LessonConcept) -> LessonConcept: return _create(db, lesson_concept)
def get_lesson_concepts(db: Session, lesson_id: str) -> list[LessonConcept]: return _all(db, select(LessonConcept).where(LessonConcept.lesson_id == lesson_id))
def get_accessible_lessons_for_student(db: Session, student_id: str) -> list[Lesson]:
    return _all(db, select(Lesson).where((Lesson.student_id.is_(None)) | (Lesson.student_id == student_id)).order_by(Lesson.title, Lesson.lesson_id))
def get_lesson_concepts_for_lessons(db: Session, lesson_ids: list[str]) -> list[LessonConcept]:
    if not lesson_ids: return []
    return _all(db, select(LessonConcept).where(LessonConcept.lesson_id.in_(lesson_ids)).order_by(LessonConcept.lesson_id, LessonConcept.concept_id))
def get_concepts_by_ids(db: Session, concept_ids: list[str]) -> list[Concept]:
    if not concept_ids: return []
    return _all(db, select(Concept).where(Concept.concept_id.in_(concept_ids)).order_by(Concept.concept_id))
def get_concept_relationships(db: Session, concept_id: str) -> list[ConceptRelationship]: return _all(db, select(ConceptRelationship).where((ConceptRelationship.from_concept_id == concept_id) | (ConceptRelationship.to_concept_id == concept_id)))
def get_concept_relationships_for_concepts(db: Session, concept_ids: list[str]) -> list[ConceptRelationship]:
    if not concept_ids: return []
    return _all(db, select(ConceptRelationship).where(ConceptRelationship.from_concept_id.in_(concept_ids), ConceptRelationship.to_concept_id.in_(concept_ids)).order_by(ConceptRelationship.relationship_id))
def create_concept_relationship(db: Session, relationship: ConceptRelationship) -> ConceptRelationship: return _create(db, relationship)
def get_student_knowledge_item(db: Session, student_id: str, concept_id: str) -> Knowledge | None: return db.scalar(select(Knowledge).where(Knowledge.student_id == student_id, Knowledge.concept_id == concept_id))
def get_student_knowledge(db: Session, student_id: str) -> list[Knowledge]: return _all(db, select(Knowledge).where(Knowledge.student_id == student_id))
def create_knowledge(db: Session, knowledge: Knowledge) -> Knowledge: return _create(db, knowledge)
def update_knowledge(db: Session, knowledge: Knowledge) -> Knowledge: return _update(db, knowledge)
def get_lesson_progress(db: Session, student_id: str, lesson_id: str) -> LessonProgress | None: return db.scalar(select(LessonProgress).where(LessonProgress.student_id == student_id, LessonProgress.lesson_id == lesson_id))
def create_lesson_progress(db: Session, progress: LessonProgress) -> LessonProgress: return _create(db, progress)
def update_lesson_progress(db: Session, progress: LessonProgress) -> LessonProgress: return _update(db, progress)
def create_video_plan(db: Session, video_plan: VideoPlan) -> VideoPlan: return _create(db, video_plan)
def get_video_plan(db: Session, video_plan_id: str) -> VideoPlan | None: return db.get(VideoPlan, video_plan_id)
def get_video_plan_for_lesson(db: Session, lesson_id: str) -> VideoPlan | None: return db.scalar(select(VideoPlan).where(VideoPlan.lesson_id == lesson_id).order_by(VideoPlan.created_at.desc()))
def update_video_plan_status(db: Session, video_plan_id: str, status: str) -> VideoPlan:
    item = db.get(VideoPlan, video_plan_id)
    if item is None: raise LookupError(f"Video plan not found: {video_plan_id}")
    item.status = status; return _update(db, item)
def create_video_scene(db: Session, scene: VideoScene) -> VideoScene: return _create(db, scene)
def get_video_scenes(db: Session, video_plan_id: str) -> list[VideoScene]: return _all(db, select(VideoScene).where(VideoScene.video_plan_id == video_plan_id).order_by(VideoScene.sequence_number))
def update_video_scene(db: Session, scene: VideoScene) -> VideoScene: return _update(db, scene)
def create_generation_job(db: Session, job: GenerationJob) -> GenerationJob: return _create(db, job)
def get_generation_job(db: Session, generation_job_id: str) -> GenerationJob | None: return db.get(GenerationJob, generation_job_id)
def get_active_video_job(db: Session, student_id: str, lesson_id: str) -> GenerationJob | None:
    active = ('QUEUED','PLANNING','RENDERING_SCENE_PREVIEWS','SCENES_RENDERED','GENERATING_AUDIO','RENDERING_SCENES','GENERATING_SUBTITLES','ASSEMBLING')
    return db.scalar(select(GenerationJob).where(GenerationJob.student_id == student_id, GenerationJob.lesson_id == lesson_id, GenerationJob.job_type == 'VIDEO', GenerationJob.status.in_(active)).order_by(GenerationJob.created_at))
def update_generation_job(db: Session, job: GenerationJob) -> GenerationJob: return _update(db, job)
def create_generated_asset(db: Session, asset: GeneratedAsset) -> GeneratedAsset: return _create(db, asset)
def get_lesson_assets(db: Session, lesson_id: str) -> list[GeneratedAsset]: return _all(db, select(GeneratedAsset).where(GeneratedAsset.lesson_id == lesson_id).order_by(GeneratedAsset.created_at))
def create_assessment(db: Session, assessment: Assessment) -> Assessment: return _create(db, assessment)
def update_assessment(db: Session, assessment: Assessment) -> Assessment: return _update(db, assessment)
def get_assessment(db: Session, assessment_id: str) -> Assessment | None: return db.get(Assessment, assessment_id)
def get_assessment_for_lesson(db: Session, lesson_id: str) -> Assessment | None: return db.scalar(select(Assessment).where(Assessment.lesson_id == lesson_id))
def get_assessment_for_student_lesson(db: Session, student_id: str, lesson_id: str) -> Assessment | None:
    return db.scalar(select(Assessment).where(Assessment.student_id == student_id, Assessment.lesson_id == lesson_id).order_by(Assessment.created_at.desc(), Assessment.assessment_id.desc()))
def create_assessment_question(db: Session, question: AssessmentQuestion) -> AssessmentQuestion: return _create(db, question)
def get_assessment_questions(db: Session, assessment_id: str) -> list[AssessmentQuestion]: return _all(db, select(AssessmentQuestion).where(AssessmentQuestion.assessment_id == assessment_id).order_by(AssessmentQuestion.created_at, AssessmentQuestion.question_id))
def create_assessment_attempt(db: Session, attempt: AssessmentAttempt) -> AssessmentAttempt: return _create(db, attempt)
def get_assessment_attempt(db: Session, attempt_id: str) -> AssessmentAttempt | None: return db.get(AssessmentAttempt, attempt_id)
def get_assessment_attempts(db: Session, assessment_id: str) -> list[AssessmentAttempt]:
    return _all(db, select(AssessmentAttempt).where(AssessmentAttempt.assessment_id == assessment_id).order_by(AssessmentAttempt.attempt_number))
def get_student_assessment_history(db: Session, student_id: str):
    return db.execute(
        select(Assessment, AssessmentAttempt, Lesson)
        .join(AssessmentAttempt, AssessmentAttempt.assessment_id == Assessment.assessment_id)
        .join(Lesson, Lesson.lesson_id == Assessment.lesson_id)
        .where(Assessment.student_id == student_id, AssessmentAttempt.student_id == student_id)
        .order_by(AssessmentAttempt.started_at.desc(), AssessmentAttempt.attempt_id.desc())
    ).all()
def get_next_attempt_number(db: Session, assessment_id: str) -> int: return (db.scalar(select(func.max(AssessmentAttempt.attempt_number)).where(AssessmentAttempt.assessment_id == assessment_id)) or 0) + 1
def update_assessment_attempt(db: Session, attempt: AssessmentAttempt) -> AssessmentAttempt: return _update(db, attempt)
def create_assessment_answer(db: Session, answer: AssessmentAnswer) -> AssessmentAnswer: return _create(db, answer)
def get_attempt_answers(db: Session, attempt_id: str) -> list[AssessmentAnswer]: return _all(db, select(AssessmentAnswer).where(AssessmentAnswer.attempt_id == attempt_id))
def create_recommendation(db: Session, recommendation: Recommendation) -> Recommendation: return _create(db, recommendation)
def get_student_recommendations(db: Session, student_id: str) -> list[Recommendation]:
    return _all(db, select(Recommendation).where(
        Recommendation.student_id == student_id, Recommendation.status == "PENDING"
    ).order_by(Recommendation.priority, Recommendation.created_at.desc(), Recommendation.recommendation_id))
def get_recommendation_records(db: Session, student_id: str, *, pending_only: bool = False):
    stmt = select(Recommendation, Lesson, Concept).outerjoin(
        Lesson, Lesson.lesson_id == Recommendation.lesson_id
    ).outerjoin(Concept, Concept.concept_id == Recommendation.concept_id).where(
        Recommendation.student_id == student_id
    )
    if pending_only:
        stmt = stmt.where(Recommendation.status == "PENDING")
    return db.execute(stmt.order_by(
        Recommendation.priority, Recommendation.created_at.desc(), Recommendation.recommendation_id
    )).all()
def get_pending_recommendation(db: Session, student_id: str, recommendation_type: str, concept_id: str | None, lesson_id: str | None) -> Recommendation | None:
    stmt = select(Recommendation).where(Recommendation.student_id == student_id, Recommendation.recommendation_type == recommendation_type, Recommendation.status == 'PENDING')
    stmt = stmt.where(Recommendation.concept_id.is_(None) if concept_id is None else Recommendation.concept_id == concept_id)
    stmt = stmt.where(Recommendation.lesson_id.is_(None) if lesson_id is None else Recommendation.lesson_id == lesson_id)
    return db.scalar(stmt.order_by(Recommendation.created_at.desc(), Recommendation.recommendation_id))
def get_recommendation(db: Session, recommendation_id: str) -> Recommendation | None: return db.get(Recommendation, recommendation_id)
def update_recommendation(db: Session, recommendation: Recommendation) -> Recommendation: return _update(db, recommendation)
def create_history_event(db: Session, history: LearningHistory) -> LearningHistory: return _create(db, history)
def get_student_history(db: Session, student_id: str) -> list[LearningHistory]: return _all(db, select(LearningHistory).where(LearningHistory.student_id == student_id).order_by(LearningHistory.created_at))

def get_student_history_page(db: Session, student_id: str, limit: int, offset: int) -> tuple[list[LearningHistory], int]:
    scope = LearningHistory.student_id == student_id
    total = db.scalar(select(func.count()).select_from(LearningHistory).where(scope)) or 0
    rows = _all(db, select(LearningHistory).where(scope).order_by(
        LearningHistory.created_at.desc(), LearningHistory.history_id.desc()
    ).limit(limit).offset(offset))
    return rows, int(total)

def get_student_completed_video_lesson_ids(db: Session, student_id: str) -> set[str]:
    return set(db.scalars(
        select(GenerationJob.lesson_id).join(Lesson, Lesson.lesson_id == GenerationJob.lesson_id)
        .where(GenerationJob.student_id == student_id, GenerationJob.status == "COMPLETED",
               ((Lesson.student_id.is_(None)) | (Lesson.student_id == student_id)))
    ).all())

def get_student_assessment_progress_rows(db: Session, student_id: str):
    return db.execute(
        select(Assessment, AssessmentAttempt, Lesson)
        .join(Lesson, Lesson.lesson_id == Assessment.lesson_id)
        .outerjoin(AssessmentAttempt, and_(
            AssessmentAttempt.assessment_id == Assessment.assessment_id,
            AssessmentAttempt.student_id == student_id,
        ))
        .where(Assessment.student_id == student_id,
               ((Lesson.student_id.is_(None)) | (Lesson.student_id == student_id)))
        .order_by(Assessment.created_at, Assessment.assessment_id,
                  AssessmentAttempt.started_at, AssessmentAttempt.attempt_id)
    ).all()
