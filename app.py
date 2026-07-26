from __future__ import annotations

import json
import logging
import os
import secrets
from datetime import datetime
from decimal import Decimal
from functools import wraps
from io import BytesIO
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from ai_service import (
    AIServiceError,
    MODEL_NAME,
    evaluate_answers,
    fallback_evaluation,
    fallback_questions,
    generate_questions as generate_ai_questions,
)
from database import Database
from reporting import build_interview_pdf


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
LOGGER = logging.getLogger(__name__)


def _application_secret() -> str:
    configured = os.getenv("FLASK_SECRET_KEY", "").strip()
    if configured:
        return configured

    secret_path = BASE_DIR / "instance" / ".secret_key"
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()

    generated = secrets.token_hex(32)
    secret_path.write_text(generated, encoding="utf-8")
    return generated


app = Flask(__name__)
app.config.update(
    SECRET_KEY=_application_secret(),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower()
    == "true",
    ALLOW_AI_FALLBACK=os.getenv("ALLOW_AI_FALLBACK", "true").lower() == "true",
)

database = Database(BASE_DIR)
database.initialize()
LOGGER.info("Database initialized with %s.", database.engine)


def _password_hash(password: str) -> str:
    # PBKDF2 fits the legacy MySQL VARCHAR(100) password column.
    return generate_password_hash(
        password,
        method="pbkdf2:sha256:600000",
        salt_length=8,
    )


def _is_password_hash(value: str) -> bool:
    return value.startswith(("pbkdf2:", "scrypt:"))


def _password_matches(stored: str, candidate: str) -> bool:
    if _is_password_hash(stored):
        try:
            return check_password_hash(stored, candidate)
        except (ValueError, TypeError):
            return False
    return secrets.compare_digest(stored, candidate)


def _seed_configured_admin() -> None:
    username = os.getenv("ADMIN_USERNAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not username or not password:
        return
    if database.fetch_one("SELECT id FROM admin WHERE username = ?", (username,)):
        return
    database.execute(
        "INSERT INTO admin (username, password) VALUES (?, ?)",
        (username, _password_hash(password)),
    )


_seed_configured_admin()


def login_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "email" not in session:
            flash("Please sign in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "admin" not in session:
            flash("Administrator sign-in is required.", "info")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def protect_post_requests() -> None:
    if request.method != "POST":
        return
    expected = session.get("_csrf_token", "")
    supplied = request.form.get("_csrf", "") or request.headers.get("X-CSRF-Token", "")
    if not expected or not supplied or not secrets.compare_digest(expected, supplied):
        abort(400, description="Your form session expired. Refresh the page and try again.")


def _safe_json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _as_float(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _format_datetime(value: Any) -> str:
    if not value:
        return "Not completed"
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        try:
            value = datetime.fromisoformat(normalized)
        except ValueError:
            return value
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y, %I:%M %p")
    return str(value)


app.jinja_env.filters["friendly_datetime"] = _format_datetime


def _prepare_interview(row: dict[str, Any]) -> dict[str, Any]:
    interview = dict(row)
    interview["overall_score"] = _as_float(interview.get("overall_score"))
    interview["strengths_list"] = _safe_json_list(interview.get("strengths"))
    interview["improvements_list"] = _safe_json_list(interview.get("improvements"))
    interview["created_display"] = _format_datetime(interview.get("created_at"))
    interview["completed_display"] = _format_datetime(interview.get("completed_at"))
    return interview


def _owned_interview(interview_id: str) -> dict[str, Any]:
    interview = database.fetch_one(
        "SELECT * FROM interviews WHERE id = ? AND user_email = ?",
        (interview_id, session["email"]),
    )
    if not interview:
        abort(404)
    return _prepare_interview(interview)


def _interview_questions(interview_id: str) -> list[dict[str, Any]]:
    questions = database.fetch_all(
        """
        SELECT id, interview_id, position, question, competency, difficulty,
               question_type, key_points
        FROM interview_questions
        WHERE interview_id = ?
        ORDER BY position
        """,
        (interview_id,),
    )
    for question in questions:
        question["key_points"] = _safe_json_list(question.get("key_points"))
    return questions


def _interview_answers(interview_id: str) -> list[dict[str, Any]]:
    answers = database.fetch_all(
        """
        SELECT a.*, q.question, q.competency, q.difficulty, q.question_type
        FROM interview_answers AS a
        JOIN interview_questions AS q ON q.id = a.question_id
        WHERE a.interview_id = ?
        ORDER BY a.position
        """,
        (interview_id,),
    )
    for answer in answers:
        answer["strengths_list"] = _safe_json_list(answer.get("strengths"))
        answer["improvements_list"] = _safe_json_list(answer.get("improvements"))
    return answers


def _dimension_scores(answers: list[dict[str, Any]]) -> dict[str, int]:
    if not answers:
        return {"accuracy": 0, "relevance": 0, "clarity": 0, "completeness": 0}
    count = len(answers)
    return {
        "accuracy": round(sum(int(item["accuracy"]) for item in answers) / count / 40 * 100),
        "relevance": round(sum(int(item["relevance"]) for item in answers) / count / 25 * 100),
        "clarity": round(sum(int(item["clarity"]) for item in answers) / count / 20 * 100),
        "completeness": round(
            sum(int(item["completeness"]) for item in answers) / count / 15 * 100
        ),
    }


@app.route("/")
def home():
    return redirect(url_for("dashboard" if "email" in session else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if "email" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        name = " ".join(request.form.get("name", "").split())[:100]
        email = request.form.get("email", "").strip().lower()[:100]
        password = request.form.get("password", "")

        if len(name) < 2:
            flash("Please enter your full name.", "error")
        elif "@" not in email or "." not in email.rsplit("@", 1)[-1]:
            flash("Please enter a valid email address.", "error")
        elif len(password) < 8:
            flash("Use at least 8 characters for your password.", "error")
        elif database.fetch_one("SELECT id FROM users WHERE email = ?", (email,)):
            flash("An account with that email already exists.", "error")
        else:
            database.execute(
                "INSERT INTO users (name, email, password) VALUES (?, ?, ?)",
                (name, email, _password_hash(password)),
            )
            flash("Account created. You can now sign in.", "success")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "email" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()[:100]
        password = request.form.get("password", "")
        user = database.fetch_one("SELECT * FROM users WHERE email = ?", (email,))

        if user and _password_matches(str(user["password"]), password):
            if not _is_password_hash(str(user["password"])):
                database.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (_password_hash(password), user["id"]),
                )
            session.clear()
            session["email"] = user["email"]
            session["name"] = user["name"]
            csrf_token()
            return redirect(url_for("dashboard"))

        flash("The email or password is incorrect.", "error")
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    stats_row = database.fetch_one(
        """
        SELECT COUNT(*) AS total, AVG(overall_score) AS average,
               MAX(overall_score) AS best
        FROM interviews
        WHERE user_email = ? AND status = 'completed'
        """,
        (session["email"],),
    ) or {"total": 0, "average": 0, "best": 0}
    stats = {
        "total": int(stats_row.get("total") or 0),
        "average": round(_as_float(stats_row.get("average"))),
        "best": round(_as_float(stats_row.get("best"))),
    }
    recent = [
        _prepare_interview(row)
        for row in database.fetch_all(
            """
            SELECT * FROM interviews
            WHERE user_email = ?
            ORDER BY created_at DESC
            LIMIT 5
            """,
            (session["email"],),
        )
    ]
    return render_template(
        "dashboard.html",
        name=session.get("name", "Candidate"),
        stats=stats,
        recent=recent,
    )


COMMON_ROLES = [
    "Software Engineer",
    "Python Developer",
    "AI / ML Engineer",
    "Data Analyst",
    "Frontend Developer",
    "Backend Developer",
    "HR / Behavioral",
]


@app.route("/interview/new/role", methods=["GET", "POST"])
@login_required
def choose_role():
    setup = session.get("interview_setup", {})
    selected_role = setup.get("role", "")
    if request.method == "POST":
        selected = request.form.get("role", "").strip()
        custom = " ".join(request.form.get("custom_role", "").split())
        role = custom if selected == "custom" else selected
        if len(role) < 2 or len(role) > 100:
            flash("Choose a role or enter a role between 2 and 100 characters.", "error")
        else:
            session["interview_setup"] = {"role": role}
            session.modified = True
            return redirect(url_for("choose_skills"))
    return render_template(
        "role.html",
        roles=COMMON_ROLES,
        selected_role=selected_role,
    )


@app.get("/interview/new/skills")
@login_required
def choose_skills():
    setup = session.get("interview_setup", {})
    if not setup.get("role"):
        return redirect(url_for("choose_role"))
    return render_template(
        "generate_questions.html",
        role=setup["role"],
        skills=setup.get("skills", ""),
        difficulty=setup.get("difficulty", "intermediate"),
        count=setup.get("count", 5),
    )


@app.route("/generate_questions", methods=["GET"])
@login_required
def generate_questions_legacy():
    return redirect(url_for("choose_role"))


@app.post("/interview/generate")
@login_required
def create_interview():
    setup = session.get("interview_setup", {})
    role = str(setup.get("role", "")).strip()
    skills = " ".join(request.form.get("skills", "").split())[:500]
    difficulty = request.form.get("difficulty", "intermediate").strip().lower()
    try:
        count = int(request.form.get("count", "5"))
    except ValueError:
        count = 5

    session["interview_setup"] = {
        "role": role,
        "skills": skills,
        "difficulty": difficulty,
        "count": count,
    }

    if not role:
        return redirect(url_for("choose_role"))
    if len(skills) < 2:
        flash("Enter at least one skill for a focused interview.", "error")
        return redirect(url_for("choose_skills"))
    if difficulty not in {"beginner", "intermediate", "advanced"}:
        flash("Choose a valid difficulty level.", "error")
        return redirect(url_for("choose_skills"))
    if count < 3 or count > 10:
        flash("Choose between 3 and 10 questions.", "error")
        return redirect(url_for("choose_skills"))

    source = "gemini"
    try:
        questions = generate_ai_questions(role, skills, count, difficulty)
    except AIServiceError:
        LOGGER.exception("Gemini question generation failed.")
        if not app.config["ALLOW_AI_FALLBACK"]:
            flash(
                "Gemini could not generate the interview right now. Please try again.",
                "error",
            )
            return redirect(url_for("choose_skills"))
        source = "backup"
        questions = fallback_questions(role, skills, count, difficulty)

    interview_id = str(uuid4())
    with database.transaction() as transaction:
        transaction.execute(
            """
            INSERT INTO interviews (
                id, user_email, role, skills, difficulty, question_count,
                status, source, model
            ) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?)
            """,
            (
                interview_id,
                session["email"],
                role,
                skills,
                difficulty,
                count,
                source,
                MODEL_NAME,
            ),
        )
        for position, question in enumerate(questions, start=1):
            transaction.execute(
                """
                INSERT INTO interview_questions (
                    interview_id, position, question, competency, difficulty,
                    question_type, key_points
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    interview_id,
                    position,
                    question["question"],
                    question["competency"],
                    question["difficulty"],
                    question["question_type"],
                    json.dumps(question["key_points"], ensure_ascii=False),
                ),
            )

    session.pop("interview_setup", None)
    return redirect(url_for("interview_ready", interview_id=interview_id))


@app.get("/interviews/<interview_id>/ready")
@login_required
def interview_ready(interview_id: str):
    interview = _owned_interview(interview_id)
    if interview["status"] == "completed":
        return redirect(url_for("interview_result", interview_id=interview_id))
    questions = _interview_questions(interview_id)
    competencies = list(dict.fromkeys(item["competency"] for item in questions))
    return render_template(
        "generated_questions.html",
        interview=interview,
        competencies=competencies,
    )


@app.get("/interviews/<interview_id>")
@login_required
def take_interview(interview_id: str):
    interview = _owned_interview(interview_id)
    if interview["status"] == "completed":
        return redirect(url_for("interview_result", interview_id=interview_id))
    if interview["status"] == "ready":
        database.execute(
            "UPDATE interviews SET status = 'in_progress' WHERE id = ?",
            (interview_id,),
        )
        interview["status"] = "in_progress"
    return render_template(
        "interview.html",
        interview=interview,
        questions=_interview_questions(interview_id),
        saved_answers={},
    )


@app.route("/interview/<category>")
@login_required
def legacy_category_interview(category: str):
    role = "HR / Behavioral" if category.lower() == "hr" else "Software Engineer"
    session["interview_setup"] = {"role": role}
    return redirect(url_for("choose_skills"))


@app.post("/interviews/<interview_id>/submit")
@login_required
def submit_interview(interview_id: str):
    interview = _owned_interview(interview_id)
    if interview["status"] == "completed":
        return redirect(url_for("interview_result", interview_id=interview_id))

    questions = _interview_questions(interview_id)
    if not questions:
        abort(409, description="This interview does not contain any questions.")

    saved_answers: dict[int, str] = {}
    items: list[dict[str, Any]] = []
    invalid_positions: list[int] = []
    for question in questions:
        answer = request.form.get(f"answer_{question['id']}", "").strip()
        saved_answers[int(question["id"])] = answer
        if len(answer) < 5:
            invalid_positions.append(int(question["position"]))
        if len(answer) > 4000:
            answer = answer[:4000]
        input_mode = request.form.get(f"input_mode_{question['id']}", "text")
        if input_mode not in {"text", "voice"}:
            input_mode = "text"
        items.append(
            {
                **question,
                "answer": answer,
                "input_mode": input_mode,
            }
        )

    if invalid_positions:
        flash(
            "Please add a complete answer for question "
            + ", ".join(str(item) for item in invalid_positions)
            + ".",
            "error",
        )
        return (
            render_template(
                "interview.html",
                interview=interview,
                questions=questions,
                saved_answers=saved_answers,
            ),
            400,
        )

    evaluation_source = "gemini"
    try:
        report = evaluate_answers(interview["role"], interview["skills"], items)
    except AIServiceError:
        LOGGER.exception("Gemini answer evaluation failed for interview %s.", interview_id)
        if not app.config["ALLOW_AI_FALLBACK"]:
            flash(
                "Gemini could not evaluate the answers right now. Your text is still on this page; please try again.",
                "error",
            )
            return (
                render_template(
                    "interview.html",
                    interview=interview,
                    questions=questions,
                    saved_answers=saved_answers,
                ),
                502,
            )
        evaluation_source = "backup"
        report = fallback_evaluation(interview["role"], interview["skills"], items)

    evaluations = {item["position"]: item for item in report["evaluations"]}
    overall_score = round(
        sum(item["score"] for item in report["evaluations"])
        / len(report["evaluations"]),
        2,
    )
    with database.transaction() as transaction:
        transaction.execute(
            "DELETE FROM interview_answers WHERE interview_id = ?",
            (interview_id,),
        )
        for item in items:
            evaluation = evaluations[item["position"]]
            transaction.execute(
                """
                INSERT INTO interview_answers (
                    interview_id, question_id, position, answer, input_mode,
                    score, accuracy, relevance, clarity, completeness, feedback,
                    strengths, improvements, sample_answer
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    interview_id,
                    item["id"],
                    item["position"],
                    item["answer"],
                    item["input_mode"],
                    evaluation["score"],
                    evaluation["accuracy"],
                    evaluation["relevance"],
                    evaluation["clarity"],
                    evaluation["completeness"],
                    evaluation["feedback"],
                    json.dumps(evaluation["strengths"], ensure_ascii=False),
                    json.dumps(evaluation["improvements"], ensure_ascii=False),
                    evaluation["sample_answer"],
                ),
            )
        transaction.execute(
            """
            UPDATE interviews
            SET status = 'completed', evaluation_source = ?, overall_score = ?,
                summary = ?, strengths = ?, improvements = ?, readiness = ?,
                completed_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                evaluation_source,
                overall_score,
                report["summary"],
                json.dumps(report["top_strengths"], ensure_ascii=False),
                json.dumps(report["priority_improvements"], ensure_ascii=False),
                report["readiness"],
                interview_id,
            ),
        )

    return redirect(url_for("interview_result", interview_id=interview_id))


@app.get("/interviews/<interview_id>/result")
@login_required
def interview_result(interview_id: str):
    interview = _owned_interview(interview_id)
    if interview["status"] != "completed":
        return redirect(url_for("take_interview", interview_id=interview_id))
    answers = _interview_answers(interview_id)
    fallback_notice = None
    if interview.get("source") == "backup" or interview.get("evaluation_source") == "backup":
        fallback_notice = (
            "Gemini was temporarily unavailable for part of this attempt, so the app used its backup coaching rubric. "
            "Start a new interview later for a fully Gemini-generated report."
        )
    return render_template(
        "result.html",
        interview=interview,
        answers=answers,
        dimensions=_dimension_scores(answers),
        fallback_notice=fallback_notice,
    )


@app.get("/interviews/<interview_id>/report.pdf")
@login_required
def download_report(interview_id: str):
    interview = _owned_interview(interview_id)
    if interview["status"] != "completed":
        abort(409, description="Complete the interview before downloading its report.")
    answers = _interview_answers(interview_id)
    interview["candidate_name"] = session.get("name", "Candidate")
    try:
        pdf_bytes = build_interview_pdf(
            interview,
            answers,
            _dimension_scores(answers),
        )
    except Exception:
        LOGGER.exception("Could not build PDF report for %s.", interview_id)
        abort(500, description="The PDF report could not be created.")

    role_slug = "-".join(
        part.lower() for part in interview["role"].split() if part.isalnum()
    )[:45] or "interview"
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{role_slug}-interview-report.pdf",
    )


@app.get("/history")
@login_required
def history():
    interviews = [
        _prepare_interview(row)
        for row in database.fetch_all(
            """
            SELECT * FROM interviews
            WHERE user_email = ?
            ORDER BY created_at DESC
            """,
            (session["email"],),
        )
    ]
    return render_template("history.html", interviews=interviews)


@app.get("/chart")
@login_required
def chart():
    return redirect(url_for("history"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()[:50]
        password = request.form.get("password", "")
        admin_user = database.fetch_one(
            "SELECT * FROM admin WHERE username = ?", (username,)
        )
        if admin_user and _password_matches(str(admin_user["password"]), password):
            if not _is_password_hash(str(admin_user["password"])):
                database.execute(
                    "UPDATE admin SET password = ? WHERE id = ?",
                    (_password_hash(password), admin_user["id"]),
                )
            session.clear()
            session["admin"] = username
            csrf_token()
            return redirect(url_for("admin"))
        flash("Invalid administrator username or password.", "error")
    return render_template("admin_login.html")


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        category = request.form.get("category", "").strip()[:50]
        question = request.form.get("question", "").strip()[:2000]
        answer = request.form.get("answer", "").strip()[:4000]
        if not category or not question or not answer:
            flash("Complete every question field.", "error")
        else:
            database.execute(
                "INSERT INTO questions (category, question, answer) VALUES (?, ?, ?)",
                (category, question, answer),
            )
            flash("Question added.", "success")
            return redirect(url_for("admin"))
    questions = database.fetch_all("SELECT * FROM questions ORDER BY id DESC")
    return render_template("admin.html", questions=questions)


@app.post("/delete_question/<int:question_id>")
@admin_required
def delete_question(question_id: int):
    database.execute("DELETE FROM questions WHERE id = ?", (question_id,))
    flash("Question deleted.", "success")
    return redirect(url_for("admin"))


@app.post("/admin_logout")
@admin_required
def admin_logout():
    session.clear()
    flash("Administrator signed out.", "success")
    return redirect(url_for("admin_login"))


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
def handle_expected_error(error):
    defaults = {
        400: ("Something needs another look", "Refresh the page and try that action again."),
        403: ("Access denied", "You do not have permission to view this page."),
        404: ("Page not found", "The page or interview you requested does not exist."),
        409: ("Interview not ready", "Finish the required interview step and try again."),
        413: ("Answer too long", "Shorten the submitted content and try again."),
    }
    code = getattr(error, "code", 500)
    title, default_message = defaults.get(code, ("Request error", "Please try again."))
    message = getattr(error, "description", None) or default_message
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(500)
def handle_server_error(error):
    LOGGER.error("Unhandled application error: %s", error)
    return (
        render_template(
            "error.html",
            code=500,
            title="We hit a temporary problem",
            message="Your data is safe. Please return to the dashboard and try again.",
        ),
        500,
    )


if __name__ == "__main__":
    app.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true",
    )
