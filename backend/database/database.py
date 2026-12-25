"""Central SQLite engine and SQLAlchemy session lifecycle."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import CheckConstraint, Engine, Integer, MetaData, String, Table, create_engine, event, inspect
from sqlalchemy.schema import CreateTable
from sqlalchemy.orm import Session, sessionmaker

from backend.config.settings import get_settings
from backend.database.models import Base


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    database_path = get_settings().database_path
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


@lru_cache(maxsize=1)
def _get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), class_=Session, autoflush=True, expire_on_commit=False)


def get_db_session() -> Session:
    """Return a new SQLAlchemy session; the caller owns closing it."""
    return _get_session_factory()()


def init_database() -> None:
    """Create all schema-defined tables if they do not already exist."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    _upgrade_generation_job_schema(engine)
    _upgrade_generation_job_status_schema(engine)
    _upgrade_legacy_lesson_schema(engine)
    _upgrade_curriculum_source_schema(engine)


def _upgrade_generation_job_schema(engine: Engine) -> None:
    """Add compatible requested-level and durable recovery columns in place."""
    if engine.dialect.name != "sqlite":
        raise RuntimeError("The generation-job compatibility upgrade requires SQLite.")
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            columns = {
                column["name"]: column
                for column in inspect(connection).get_columns("generation_jobs")
            }
            if "requested_level" not in columns:
                connection.exec_driver_sql(
                    "ALTER TABLE generation_jobs "
                    "ADD COLUMN requested_level INTEGER "
                    "CHECK (requested_level IS NULL OR requested_level IN (1, 2, 3))"
                )
            recovery_column = columns.get("planning_recovery_count")
            if recovery_column is None:
                connection.exec_driver_sql(
                    "ALTER TABLE generation_jobs "
                    "ADD COLUMN planning_recovery_count INTEGER NOT NULL DEFAULT 0 "
                    "CHECK (planning_recovery_count IN (0, 1))"
                )
            else:
                default = str(recovery_column.get("default")).strip("'\" ")
                table_sql = connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                    ("generation_jobs",),
                ).scalar_one_or_none()
                normalized_sql = " ".join((table_sql or "").lower().split())
                if (
                    not isinstance(recovery_column.get("type"), Integer)
                    or recovery_column.get("nullable")
                    or default != "0"
                    or "planning_recovery_count in (0, 1)" not in normalized_sql
                ):
                    raise RuntimeError(
                        "The generation-job recovery counter schema is incompatible."
                    )
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _upgrade_generation_job_status_schema(engine: Engine) -> None:
    """Transactionally replace the SQLite job status CHECK without losing rows."""
    if engine.dialect.name != "sqlite":
        raise RuntimeError("The generation-job status upgrade requires SQLite.")

    table_name = "generation_jobs"
    temp_name = "generation_jobs__lifecycle_upgrade"
    status_values = (
        "QUEUED", "PLANNING", "RENDERING_SCENE_PREVIEWS", "SCENES_RENDERED",
        "GENERATING_AUDIO", "RENDERING_SCENES", "GENERATING_SUBTITLES",
        "ASSEMBLING", "COMPLETED", "FAILED",
    )
    allowed_status_sql = "status IN (" + ",".join(
        f"'{status}'" for status in status_values
    ) + ")"

    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            foreign_keys_enabled = connection.exec_driver_sql(
                "PRAGMA foreign_keys"
            ).scalar_one()
            if foreign_keys_enabled != 1:
                raise RuntimeError("SQLite foreign-key enforcement must be enabled for this upgrade.")

            table_sql = connection.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type=? AND name=?",
                ("table", table_name),
            ).scalar_one_or_none()
            if table_sql is None:
                raise RuntimeError("The generation_jobs table is missing.")
            normalized_sql = " ".join(table_sql.lower().split())
            if all(f"'{status.lower()}'" in normalized_sql for status in status_values):
                connection.commit()
                return

            reflected = Table(table_name, MetaData(), autoload_with=connection)
            expected_columns = set(Base.metadata.tables[table_name].columns.keys())
            actual_columns = set(reflected.columns.keys())
            if actual_columns != expected_columns:
                raise RuntimeError(
                    "The generation_jobs columns do not match the supported upgrade schema."
                )

            inspector = inspect(connection)
            inbound = [
                (candidate, foreign_key)
                for candidate in inspector.get_table_names()
                if candidate != table_name
                for foreign_key in inspector.get_foreign_keys(candidate)
                if foreign_key.get("referred_table") == table_name
            ]
            if inbound:
                raise RuntimeError(
                    "The generation_jobs table has inbound foreign keys that this upgrade does not support."
                )

            status_checks = [
                constraint
                for constraint in reflected.constraints
                if isinstance(constraint, CheckConstraint)
                and "status" in str(constraint.sqltext).lower()
                and " in " in f" {str(constraint.sqltext).lower()} "
            ]
            if len(status_checks) != 1:
                raise RuntimeError(
                    "The generation_jobs status CHECK could not be identified unambiguously."
                )
            old_check = status_checks[0]
            reflected.constraints.remove(old_check)
            reflected.append_constraint(
                CheckConstraint(allowed_status_sql, name=old_check.name)
            )

            indexes = [
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type=? AND tbl_name=? AND sql IS NOT NULL",
                    ("index", table_name),
                ).all()
            ]
            triggers = [
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type=? AND tbl_name=? AND sql IS NOT NULL",
                    ("trigger", table_name),
                ).all()
            ]

            migration_metadata = MetaData()
            referenced_tables = {
                foreign_key.target_fullname.rsplit(".", 1)[0]
                for foreign_key in reflected.foreign_keys
            }
            for referenced_table in sorted(referenced_tables):
                Table(referenced_table, migration_metadata, autoload_with=connection)
            replacement = reflected.to_metadata(migration_metadata, name=temp_name)
            connection.exec_driver_sql(
                str(CreateTable(replacement).compile(dialect=engine.dialect))
            )
            columns = ", ".join(f'"{column.name}"' for column in reflected.columns)
            connection.exec_driver_sql(
                f'INSERT INTO "{temp_name}" ({columns}) '
                f'SELECT {columns} FROM "{table_name}"'
            )
            connection.exec_driver_sql(f'DROP TABLE "{table_name}"')
            connection.exec_driver_sql(
                f'ALTER TABLE "{temp_name}" RENAME TO "{table_name}"'
            )
            for statement in indexes + triggers:
                connection.exec_driver_sql(statement)
            violations = connection.exec_driver_sql(
                "PRAGMA foreign_key_check(generation_jobs)"
            ).all()
            if violations:
                raise RuntimeError("The generation_jobs upgrade produced foreign-key violations.")
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _upgrade_legacy_lesson_schema(engine: Engine) -> None:
    """Safely rebuild only lessons when upgrading the pre-global-lesson schema."""
    table_name = "lessons"
    nullable_fields = {
        "student_id", "level", "objective", "original_input", "notes",
        "lesson_json", "status",
    }
    columns = {column["name"]: column for column in inspect(engine).get_columns(table_name)}
    with engine.connect() as connection:
        table_sql = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).scalar_one()
    normalized_sql = " ".join(table_sql.lower().split())
    needs_rebuild = (
        any(not columns[name]["nullable"] for name in nullable_fields)
        or "level is null or" not in normalized_sql
        or "status is null or" not in normalized_sql
    )
    if not needs_rebuild:
        return

    lesson_table = Base.metadata.tables[table_name]
    migration_metadata = MetaData()
    Table("students", migration_metadata, autoload_with=engine)
    Table("learning_paths", migration_metadata, autoload_with=engine)
    migration_table = lesson_table.to_metadata(
        migration_metadata, name="lessons__phase3_upgrade"
    )
    create_sql = str(CreateTable(migration_table).compile(dialect=engine.dialect))
    existing_column_names = {column["name"] for column in inspect(engine).get_columns(table_name)}
    target_columns = list(lesson_table.columns)
    insert_columns = ", ".join(f'"{column.name}"' for column in target_columns)
    selected_columns = ", ".join(
        f'"{column.name}"' if column.name in existing_column_names else "NULL"
        for column in target_columns
    )

    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        transaction = connection.begin()
        try:
            connection.exec_driver_sql(create_sql)
            connection.exec_driver_sql(
                f'INSERT INTO "lessons__phase3_upgrade" ({insert_columns}) '
                f'SELECT {selected_columns} FROM "lessons"'
            )
            connection.exec_driver_sql('DROP TABLE "lessons"')
            connection.exec_driver_sql(
                'ALTER TABLE "lessons__phase3_upgrade" RENAME TO "lessons"'
            )
            transaction.commit()
        except Exception:
            transaction.rollback()
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def _upgrade_curriculum_source_schema(engine: Engine) -> None:
    """Add the student-lesson curriculum source link and its partial uniqueness.

    Both SQLite DDL statements run under one reserved write transaction. Existing
    lessons receive NULL, so legacy/ad-hoc records are preserved without inferred
    provenance. If a partially applied or incompatible schema is found, the
    transaction is rolled back rather than repaired speculatively.
    """
    if engine.dialect.name != "sqlite":
        raise RuntimeError("The curriculum-source compatibility upgrade requires SQLite.")

    index_name = "uq_lesson_student_source_level"
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
                raise RuntimeError("SQLite foreign-key enforcement must be enabled for this upgrade.")
            columns = {column["name"]: column for column in inspect(connection).get_columns("lessons")}
            if "source_curriculum_lesson_id" not in columns:
                connection.exec_driver_sql(
                    "ALTER TABLE lessons ADD COLUMN source_curriculum_lesson_id VARCHAR "
                    "REFERENCES lessons(lesson_id)"
                )
            elif not isinstance(columns["source_curriculum_lesson_id"]["type"], String):
                raise RuntimeError("The curriculum-source column has an unsupported type.")

            foreign_keys = inspect(connection).get_foreign_keys("lessons")
            source_foreign_key = any(
                key.get("constrained_columns") == ["source_curriculum_lesson_id"]
                and key.get("referred_table") == "lessons"
                and key.get("referred_columns") == ["lesson_id"]
                for key in foreign_keys
            )
            if not source_foreign_key:
                raise RuntimeError("The curriculum-source foreign key is missing or incompatible.")

            index_rows = connection.exec_driver_sql("PRAGMA index_list('lessons')").mappings().all()
            existing = next((row for row in index_rows if row["name"] == index_name), None)
            if existing is None:
                duplicate = connection.exec_driver_sql(
                    "SELECT student_id, source_curriculum_lesson_id, level, COUNT(*) "
                    "FROM lessons WHERE source_curriculum_lesson_id IS NOT NULL "
                    "GROUP BY student_id, source_curriculum_lesson_id, level HAVING COUNT(*) > 1 LIMIT 1"
                ).first()
                if duplicate is not None:
                    raise RuntimeError("Existing curriculum derivatives violate the required unique key.")
                connection.exec_driver_sql(
                    f"CREATE UNIQUE INDEX {index_name} ON lessons "
                    "(student_id, source_curriculum_lesson_id, level) "
                    "WHERE source_curriculum_lesson_id IS NOT NULL"
                )
            else:
                index_columns = [row["name"] for row in connection.exec_driver_sql(
                    f"PRAGMA index_info('{index_name}')"
                ).mappings().all()]
                index_sql = connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (index_name,)
                ).scalar_one_or_none()
                normalized_index_sql = " ".join((index_sql or "").lower().split())
                if (existing["unique"] != 1 or existing["partial"] != 1
                        or index_columns != ["student_id", "source_curriculum_lesson_id", "level"]
                        or "where source_curriculum_lesson_id is not null" not in normalized_index_sql):
                    raise RuntimeError("The curriculum-source unique index is incompatible.")

            if connection.exec_driver_sql("PRAGMA foreign_key_check(lessons)").all():
                raise RuntimeError("The curriculum-source upgrade found foreign-key violations.")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
