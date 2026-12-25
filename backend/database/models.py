"""SQLAlchemy models matching the frozen WH V1 database schema."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None: return None
        if value.tzinfo is None: return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class Base(DeclarativeBase): pass


class Student(Base):
    __tablename__ = "students"
    student_id = Column(String, primary_key=True); name = Column(String, nullable=False); email = Column(String, nullable=False, unique=True); password_hash = Column(String, nullable=False)
    created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False); last_login_at = Column(UTCDateTime); is_active = Column(Boolean, nullable=False, default=True)

class Course(Base):
    __tablename__ = "courses"
    course_id = Column(String, primary_key=True); title = Column(String, nullable=False); description = Column(Text, nullable=False); difficulty = Column(String, nullable=False); created_by = Column(String); is_active = Column(Boolean, nullable=False, default=True); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)

class LearningPath(Base):
    __tablename__ = "learning_paths"
    learning_path_id = Column(String, primary_key=True); course_id = Column(String, ForeignKey("courses.course_id"), nullable=False); student_id = Column(String, ForeignKey("students.student_id")); title = Column(String, nullable=False); description = Column(Text, nullable=False); path_type = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("path_type IN ('PREDEFINED','PERSONALIZED','AI_GENERATED')"),)

class Lesson(Base):
    __tablename__ = "lessons"
    lesson_id = Column(String, primary_key=True); learning_path_id = Column(String, ForeignKey("learning_paths.learning_path_id")); student_id = Column(String, ForeignKey("students.student_id")); source_curriculum_lesson_id = Column(String, ForeignKey("lessons.lesson_id")); topic = Column(String, nullable=False); level = Column(Integer); title = Column(String, nullable=False); objective = Column(Text); original_input = Column(Text); notes = Column(Text); lesson_json = Column(Text); status = Column(String); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (
        CheckConstraint("level IS NULL OR level IN (1,2,3)"),
        CheckConstraint("status IS NULL OR status IN ('GENERATED','FAILED')"),
        Index(
            "uq_lesson_student_source_level",
            "student_id", "source_curriculum_lesson_id", "level",
            unique=True,
            sqlite_where=text("source_curriculum_lesson_id IS NOT NULL"),
        ),
    )

class LearningPathItem(Base):
    __tablename__ = "learning_path_items"
    learning_path_item_id = Column(String, primary_key=True); learning_path_id = Column(String, ForeignKey("learning_paths.learning_path_id"), nullable=False); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); sequence_number = Column(Integer, nullable=False); is_required = Column(Boolean, nullable=False); created_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (UniqueConstraint("learning_path_id", "sequence_number"),)

class Concept(Base):
    __tablename__ = "concepts"
    concept_id = Column(String, primary_key=True); name = Column(String, nullable=False, unique=True); description = Column(Text, nullable=False); difficulty = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)

class LessonConcept(Base):
    __tablename__ = "lesson_concepts"
    lesson_id = Column(String, ForeignKey("lessons.lesson_id"), primary_key=True)
    concept_id = Column(String, ForeignKey("concepts.concept_id"), primary_key=True)
    importance = Column(Float, nullable=False)
    __table_args__ = (CheckConstraint("importance >= 0 AND importance <= 1"),)

class ConceptRelationship(Base):
    __tablename__ = "concept_relationships"
    relationship_id = Column(String, primary_key=True); from_concept_id = Column(String, ForeignKey("concepts.concept_id"), nullable=False); to_concept_id = Column(String, ForeignKey("concepts.concept_id"), nullable=False); relationship_type = Column(String, nullable=False); strength = Column(Float, nullable=False); created_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (UniqueConstraint("from_concept_id", "to_concept_id", "relationship_type"), CheckConstraint("relationship_type IN ('PREREQUISITE_OF','REQUIRES','PART_OF','RELATED_TO')"), CheckConstraint("strength >= 0 AND strength <= 1"))

class Knowledge(Base):
    __tablename__ = "knowledge"
    knowledge_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); concept_id = Column(String, ForeignKey("concepts.concept_id"), nullable=False); mastery_score = Column(Float, nullable=False); confidence_score = Column(Float, nullable=False); status = Column(String, nullable=False); attempt_count = Column(Integer, nullable=False); correct_count = Column(Integer, nullable=False); last_assessed_at = Column(UTCDateTime); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (UniqueConstraint("student_id", "concept_id"), CheckConstraint("mastery_score >= 0 AND mastery_score <= 1"), CheckConstraint("confidence_score >= 0 AND confidence_score <= 1"), CheckConstraint("status IN ('UNKNOWN','WEAK','DEVELOPING','STRONG','MASTERED')"))

class LessonProgress(Base):
    __tablename__ = "lesson_progress"
    lesson_progress_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); status = Column(String, nullable=False); video_watched = Column(Boolean, nullable=False); video_completed = Column(Boolean, nullable=False); assessment_completed = Column(Boolean, nullable=False); progress_percent = Column(Float, nullable=False); started_at = Column(UTCDateTime); completed_at = Column(UTCDateTime); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (UniqueConstraint("student_id", "lesson_id"), CheckConstraint("status IN ('NOT_STARTED','IN_PROGRESS','COMPLETED')"), CheckConstraint("progress_percent >= 0 AND progress_percent <= 100"))

class VideoPlan(Base):
    __tablename__ = "video_plans"
    video_plan_id = Column(String, primary_key=True); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); plan_json = Column(Text, nullable=False); status = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("status IN ('PLANNED','VALIDATED','FAILED')"),)

class VideoScene(Base):
    __tablename__ = "video_scenes"
    scene_id = Column(String, primary_key=True); video_plan_id = Column(String, ForeignKey("video_plans.video_plan_id"), nullable=False); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); sequence_number = Column(Integer, nullable=False); purpose = Column(Text, nullable=False); narration = Column(Text, nullable=False); visual_json = Column(Text, nullable=False); target_duration = Column(Float, nullable=False); transitions_json = Column(Text, nullable=False); emphasis_json = Column(Text, nullable=False); actual_duration = Column(Float); status = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (UniqueConstraint("video_plan_id", "sequence_number"), CheckConstraint("status IN ('PLANNED','VALIDATED','AUDIO_GENERATED','RENDERED','SYNCHRONIZED','FAILED')"),)

class GenerationJob(Base):
    __tablename__ = "generation_jobs"
    generation_job_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); video_plan_id = Column(String, ForeignKey("video_plans.video_plan_id")); requested_level = Column(Integer, nullable=True); planning_recovery_count = Column(Integer, nullable=False, default=0, server_default="0"); job_type = Column(String, nullable=False); status = Column(String, nullable=False); progress_percent = Column(Float, nullable=False); error_message = Column(Text); started_at = Column(UTCDateTime); completed_at = Column(UTCDateTime); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("job_type = 'VIDEO'"), CheckConstraint("status IN ('QUEUED','PLANNING','RENDERING_SCENE_PREVIEWS','SCENES_RENDERED','GENERATING_AUDIO','RENDERING_SCENES','GENERATING_SUBTITLES','ASSEMBLING','COMPLETED','FAILED')"), CheckConstraint("progress_percent >= 0 AND progress_percent <= 100"), CheckConstraint("requested_level IS NULL OR requested_level IN (1, 2, 3)"), CheckConstraint("planning_recovery_count IN (0, 1)"),)

class GeneratedAsset(Base):
    __tablename__ = "generated_assets"
    asset_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); video_plan_id = Column(String, ForeignKey("video_plans.video_plan_id")); scene_id = Column(String, ForeignKey("video_scenes.scene_id")); asset_type = Column(String, nullable=False); file_path = Column(String, nullable=False); file_size = Column(Integer, nullable=False); created_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("asset_type IN ('AUDIO','VIDEO','SUBTITLE','IMAGE','FINAL_VIDEO')"), CheckConstraint("(asset_type IN ('AUDIO','VIDEO','SUBTITLE') AND scene_id IS NOT NULL) OR (asset_type = 'IMAGE') OR (asset_type = 'FINAL_VIDEO' AND scene_id IS NULL)"),)

class Assessment(Base):
    __tablename__ = "assessments"
    assessment_id = Column(String, primary_key=True); lesson_id = Column(String, ForeignKey("lessons.lesson_id"), nullable=False); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); title = Column(String, nullable=False); instructions = Column(Text, nullable=False); total_questions = Column(Integer, nullable=False); status = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); updated_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("status IN ('READY','COMPLETED')"),)

class AssessmentQuestion(Base):
    __tablename__ = "assessment_questions"
    question_id = Column(String, primary_key=True); assessment_id = Column(String, ForeignKey("assessments.assessment_id"), nullable=False); concept_id = Column(String, ForeignKey("concepts.concept_id"), nullable=False); question_type = Column(String, nullable=False); question_text = Column(Text, nullable=False); options_json = Column(Text); correct_answer = Column(Text, nullable=False); explanation = Column(Text, nullable=False); difficulty = Column(String, nullable=False); marks = Column(Float, nullable=False); created_at = Column(UTCDateTime, nullable=False)
    __table_args__ = (CheckConstraint("question_type IN ('MCQ','FILL_BLANK','SHORT_ANSWER','CODE_OUTPUT')"), CheckConstraint("(question_type = 'MCQ' AND options_json IS NOT NULL) OR (question_type != 'MCQ' AND options_json IS NULL)"),)

class AssessmentAttempt(Base):
    __tablename__ = "assessment_attempts"
    attempt_id = Column(String, primary_key=True); assessment_id = Column(String, ForeignKey("assessments.assessment_id"), nullable=False); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); attempt_number = Column(Integer, nullable=False); score = Column(Float); percentage = Column(Float); status = Column(String, nullable=False); started_at = Column(UTCDateTime, nullable=False); completed_at = Column(UTCDateTime)
    __table_args__ = (UniqueConstraint("assessment_id", "attempt_number"), CheckConstraint("status IN ('IN_PROGRESS','COMPLETED')"),)

class AssessmentAnswer(Base):
    __tablename__ = "assessment_answers"
    answer_id = Column(String, primary_key=True); attempt_id = Column(String, ForeignKey("assessment_attempts.attempt_id"), nullable=False); question_id = Column(String, ForeignKey("assessment_questions.question_id"), nullable=False); student_answer = Column(Text, nullable=False); is_correct = Column(Boolean); score = Column(Float); feedback = Column(Text); evaluated_at = Column(UTCDateTime)
    __table_args__ = (UniqueConstraint("attempt_id", "question_id"),)

class Recommendation(Base):
    __tablename__ = "recommendations"
    recommendation_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); concept_id = Column(String, ForeignKey("concepts.concept_id")); lesson_id = Column(String, ForeignKey("lessons.lesson_id")); recommendation_type = Column(String, nullable=False); reason = Column(Text, nullable=False); priority = Column(Integer, nullable=False); status = Column(String, nullable=False); created_at = Column(UTCDateTime, nullable=False); completed_at = Column(UTCDateTime)
    __table_args__ = (CheckConstraint("recommendation_type IN ('PREREQUISITE','REMEDIAL','NEXT_LESSON','REVIEW')"), CheckConstraint("status IN ('PENDING','COMPLETED')"), CheckConstraint("concept_id IS NOT NULL OR lesson_id IS NOT NULL"),)

class LearningHistory(Base):
    __tablename__ = "learning_history"
    history_id = Column(String, primary_key=True); student_id = Column(String, ForeignKey("students.student_id"), nullable=False); event_type = Column(String, nullable=False); entity_type = Column(String, nullable=False); entity_id = Column(String, nullable=False); metadata_json = Column(Text, nullable=False); created_at = Column(UTCDateTime, nullable=False)
