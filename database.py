"""Database compatibility layer for the interview application.

The original project uses MySQL.  For a zero-setup development experience the
application can also fall back to SQLite when MySQL is unavailable.  Queries in
the rest of the app use ``?`` placeholders and this module translates them for
MySQL.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence


LOGGER = logging.getLogger(__name__)


class Transaction:
    def __init__(self, database: "Database", cursor: Any) -> None:
        self.database = database
        self.cursor = cursor

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        self.cursor.execute(self.database.prepare(sql), tuple(params))
        return self.cursor

    def executemany(self, sql: str, params: Iterable[Sequence[Any]]) -> Any:
        self.cursor.executemany(
            self.database.prepare(sql), [tuple(item) for item in params]
        )
        return self.cursor


class Database:
    """Small connection-per-operation wrapper supporting MySQL and SQLite."""

    def __init__(self, base_dir: Path) -> None:
        requested = os.getenv("DB_ENGINE", "auto").strip().lower()
        if requested not in {"auto", "mysql", "sqlite"}:
            raise ValueError("DB_ENGINE must be auto, mysql, or sqlite")

        self.base_dir = base_dir
        self.sqlite_path = Path(
            os.getenv("DATABASE_PATH", str(base_dir / "instance" / "interview.db"))
        )
        self.mysql_connector = None
        self.engine = "sqlite"

        if requested in {"auto", "mysql"}:
            try:
                import mysql.connector  # type: ignore

                self.mysql_connector = mysql.connector
                connection = self._mysql_connection()
                connection.close()
                self.engine = "mysql"
            except Exception as error:
                if requested == "mysql":
                    raise RuntimeError("Unable to connect to the configured MySQL database") from error
                LOGGER.warning("MySQL is unavailable; using the local SQLite database instead.")

        if self.engine == "sqlite":
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    def _mysql_connection(self) -> Any:
        if self.mysql_connector is None:
            raise RuntimeError("mysql-connector-python is not installed")
        return self.mysql_connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", "mysql"),
            database=os.getenv("DB_NAME", "ai_interview_system"),
            connection_timeout=5,
        )

    def connection(self) -> Any:
        if self.engine == "mysql":
            return self._mysql_connection()

        connection = sqlite3.connect(self.sqlite_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def cursor(self, connection: Any) -> Any:
        if self.engine == "mysql":
            return connection.cursor(dictionary=True)
        return connection.cursor()

    def prepare(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.engine == "mysql" else sql

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        return dict(row)

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        connection = self.connection()
        cursor = self.cursor(connection)
        try:
            cursor.execute(self.prepare(sql), tuple(params))
            return self._row_to_dict(cursor.fetchone())
        finally:
            cursor.close()
            connection.close()

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        connection = self.connection()
        cursor = self.cursor(connection)
        try:
            cursor.execute(self.prepare(sql), tuple(params))
            return [dict(row) for row in cursor.fetchall()]
        finally:
            cursor.close()
            connection.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        connection = self.connection()
        cursor = self.cursor(connection)
        try:
            cursor.execute(self.prepare(sql), tuple(params))
            connection.commit()
            return int(cursor.lastrowid or 0)
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        connection = self.connection()
        cursor = self.cursor(connection)
        try:
            yield Transaction(self, cursor)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def initialize(self) -> None:
        """Create all tables required by both the legacy and AI workflows."""
        if self.engine == "mysql":
            statements = self._mysql_schema()
        else:
            statements = self._sqlite_schema()

        with self.transaction() as transaction:
            for statement in statements:
                transaction.execute(statement)

    @staticmethod
    def _mysql_schema() -> list[str]:
        return [
            """
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                email VARCHAR(100) NOT NULL,
                password VARCHAR(100) NOT NULL,
                UNIQUE KEY users_email_unique (email)
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS admin (
                id INT AUTO_INCREMENT PRIMARY KEY,
                username VARCHAR(50) NOT NULL,
                password VARCHAR(100) NOT NULL,
                UNIQUE KEY admin_username_unique (username)
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS questions (
                id INT AUTO_INCREMENT PRIMARY KEY,
                category VARCHAR(50),
                question TEXT,
                answer TEXT
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS results (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_email VARCHAR(100),
                category VARCHAR(50),
                score INT,
                total INT
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS interviews (
                id VARCHAR(36) PRIMARY KEY,
                user_email VARCHAR(100) NOT NULL,
                role VARCHAR(100) NOT NULL,
                skills TEXT NOT NULL,
                difficulty VARCHAR(20) NOT NULL,
                question_count INT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'ready',
                source VARCHAR(20) NOT NULL DEFAULT 'gemini',
                model VARCHAR(80),
                evaluation_source VARCHAR(20),
                overall_score DECIMAL(5,2),
                summary TEXT,
                strengths TEXT,
                improvements TEXT,
                readiness VARCHAR(40),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP NULL DEFAULT NULL,
                INDEX interviews_user_created_idx (user_email, created_at)
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS interview_questions (
                id INT AUTO_INCREMENT PRIMARY KEY,
                interview_id VARCHAR(36) NOT NULL,
                position INT NOT NULL,
                question TEXT NOT NULL,
                competency VARCHAR(100) NOT NULL,
                difficulty VARCHAR(20) NOT NULL,
                question_type VARCHAR(20) NOT NULL,
                key_points TEXT NOT NULL,
                UNIQUE KEY interview_question_position_unique (interview_id, position),
                INDEX interview_questions_interview_idx (interview_id)
            ) ENGINE=InnoDB
            """,
            """
            CREATE TABLE IF NOT EXISTS interview_answers (
                id INT AUTO_INCREMENT PRIMARY KEY,
                interview_id VARCHAR(36) NOT NULL,
                question_id INT NOT NULL,
                position INT NOT NULL,
                answer TEXT NOT NULL,
                input_mode VARCHAR(20) NOT NULL DEFAULT 'text',
                score INT NOT NULL,
                accuracy INT NOT NULL,
                relevance INT NOT NULL,
                clarity INT NOT NULL,
                completeness INT NOT NULL,
                feedback TEXT NOT NULL,
                strengths TEXT NOT NULL,
                improvements TEXT NOT NULL,
                sample_answer TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY interview_answer_position_unique (interview_id, position),
                INDEX interview_answers_interview_idx (interview_id)
            ) ENGINE=InnoDB
            """,
        ]

    @staticmethod
    def _sqlite_schema() -> list[str]:
        return [
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS admin (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT,
                question TEXT,
                answer TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_email TEXT,
                category TEXT,
                score INTEGER,
                total INTEGER
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS interviews (
                id TEXT PRIMARY KEY,
                user_email TEXT NOT NULL,
                role TEXT NOT NULL,
                skills TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                question_count INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'ready',
                source TEXT NOT NULL DEFAULT 'gemini',
                model TEXT,
                evaluation_source TEXT,
                overall_score REAL,
                summary TEXT,
                strengths TEXT,
                improvements TEXT,
                readiness TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS interviews_user_created_idx ON interviews(user_email, created_at)",
            """
            CREATE TABLE IF NOT EXISTS interview_questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                interview_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                question TEXT NOT NULL,
                competency TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                question_type TEXT NOT NULL,
                key_points TEXT NOT NULL,
                UNIQUE(interview_id, position)
            )
            """,
            "CREATE INDEX IF NOT EXISTS interview_questions_interview_idx ON interview_questions(interview_id)",
            """
            CREATE TABLE IF NOT EXISTS interview_answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                interview_id TEXT NOT NULL,
                question_id INTEGER NOT NULL,
                position INTEGER NOT NULL,
                answer TEXT NOT NULL,
                input_mode TEXT NOT NULL DEFAULT 'text',
                score INTEGER NOT NULL,
                accuracy INTEGER NOT NULL,
                relevance INTEGER NOT NULL,
                clarity INTEGER NOT NULL,
                completeness INTEGER NOT NULL,
                feedback TEXT NOT NULL,
                strengths TEXT NOT NULL,
                improvements TEXT NOT NULL,
                sample_answer TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(interview_id, position)
            )
            """,
            "CREATE INDEX IF NOT EXISTS interview_answers_interview_idx ON interview_answers(interview_id)",
        ]
