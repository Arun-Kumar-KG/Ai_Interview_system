from __future__ import annotations

import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse


# The application initializes its database while it is imported. Keep these
# assignments above the app import so tests can never connect to local MySQL or
# make a real Gemini request.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
os.chdir(PROJECT_ROOT)
os.environ["DB_ENGINE"] = "sqlite"
os.environ["DATABASE_PATH"] = "instance/test-suite.db"
os.environ["ALLOW_AI_FALLBACK"] = "true"
os.environ["FLASK_SECRET_KEY"] = "test-suite-secret-key-not-for-production"
os.environ["GEMINI_API_KEY"] = ""
os.environ["ADMIN_USERNAME"] = ""
os.environ["ADMIN_PASSWORD"] = ""

import app as app_module  # noqa: E402
from ai_service import AIServiceError  # noqa: E402
from werkzeug.security import check_password_hash  # noqa: E402


PASSWORD = "CorrectHorse42!"

DETERMINISTIC_QUESTIONS = [
    {
        "question": "How do you structure a Flask application so that it remains maintainable?",
        "competency": "Flask architecture",
        "difficulty": "intermediate",
        "question_type": "conceptual",
        "key_points": ["blueprints", "separation of concerns", "testing"],
    },
    {
        "question": "How would you investigate a slow Python API endpoint?",
        "competency": "Performance debugging",
        "difficulty": "intermediate",
        "question_type": "practical",
        "key_points": ["measurement", "profiling", "database queries"],
    },
    {
        "question": "Describe a testing strategy for a Flask endpoint backed by SQLite.",
        "competency": "Automated testing",
        "difficulty": "intermediate",
        "question_type": "practical",
        "key_points": ["test client", "isolated database", "assertions"],
    },
]


def deterministic_evaluation(role: str, skills: str, items: list[dict]) -> dict:
    """Return a stable, schema-compatible report without contacting Gemini."""
    evaluations = []
    for item in items:
        evaluations.append(
            {
                "position": item["position"],
                "score": 82,
                "accuracy": 33,
                "relevance": 21,
                "clarity": 16,
                "completeness": 12,
                "feedback": f"Deterministic feedback for question {item['position']}.",
                "strengths": ["The response follows a clear technical sequence."],
                "improvements": ["Add one measurable outcome to the example."],
                "sample_answer": (
                    "I would clarify the goal, measure the current behaviour, apply "
                    "the smallest justified change, and verify the result with tests."
                ),
            }
        )
    return {
        "evaluations": evaluations,
        "summary": f"Deterministic coaching summary for the {role} interview.",
        "top_strengths": ["Clear structure", "Relevant technical reasoning"],
        "priority_improvements": ["Quantify outcomes", "Explain trade-offs"],
        "readiness": "Interview ready",
    }


class InterviewApplicationTestCase(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        app_module.app.config.update(
            TESTING=True,
            ALLOW_AI_FALLBACK=True,
        )
        self.client = app_module.app.test_client()
        self._clean_database()

    def _clean_database(self) -> None:
        """Give every test a clean, deterministic application database."""
        tables = (
            "interview_answers",
            "interview_questions",
            "interviews",
            "results",
            "questions",
            "admin",
            "users",
        )
        with app_module.database.transaction() as transaction:
            for table in tables:
                transaction.execute(f"DELETE FROM {table}")
            transaction.execute(
                "DELETE FROM sqlite_sequence WHERE name IN (?, ?, ?, ?, ?, ?)",
                ("interview_answers", "interview_questions", "results", "questions", "admin", "users"),
            )

    def _csrf_token(self) -> str:
        with self.client.session_transaction() as flask_session:
            token = flask_session.get("_csrf_token")
        if token:
            return str(token)

        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as flask_session:
            token = flask_session.get("_csrf_token")
        self.assertTrue(token, "The rendered login form did not create a CSRF token")
        return str(token)

    def _register(
        self,
        email: str,
        *,
        name: str = "Test Candidate",
        password: str = PASSWORD,
    ):
        return self.client.post(
            "/register",
            data={
                "_csrf": self._csrf_token(),
                "name": name,
                "email": email,
                "password": password,
            },
            follow_redirects=False,
        )

    def _login(self, email: str, *, password: str = PASSWORD):
        return self.client.post(
            "/login",
            data={
                "_csrf": self._csrf_token(),
                "email": email,
                "password": password,
            },
            follow_redirects=False,
        )

    def _register_and_login(
        self,
        email: str,
        *,
        name: str = "Test Candidate",
    ) -> None:
        register_response = self._register(email, name=name)
        self.assertEqual(register_response.status_code, 302)
        self.assertEqual(urlparse(register_response.location).path, "/login")

        login_response = self._login(email)
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(urlparse(login_response.location).path, "/dashboard")

    def _select_role(self, role: str = "Python Developer") -> None:
        response = self.client.post(
            "/interview/new/role",
            data={
                "_csrf": self._csrf_token(),
                "role": role,
                "custom_role": "",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlparse(response.location).path, "/interview/new/skills")

    def _create_ready_interview(self) -> str:
        self._select_role()
        with patch.object(
            app_module,
            "generate_ai_questions",
            return_value=DETERMINISTIC_QUESTIONS,
        ):
            response = self.client.post(
                "/interview/generate",
                data={
                    "_csrf": self._csrf_token(),
                    "skills": "Python, Flask, SQLite",
                    "difficulty": "intermediate",
                    "count": "3",
                },
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 302)
        match = re.fullmatch(
            r"/interviews/([^/]+)/ready",
            urlparse(response.location).path,
        )
        self.assertIsNotNone(match)
        return match.group(1)

    def test_registration_login_and_password_hashing(self) -> None:
        register_page = self.client.get("/register")
        self.assertEqual(register_page.status_code, 200)
        self.assertIn('name="_csrf"', register_page.get_data(as_text=True))

        response = self._register("candidate@example.com", name="Casey Candidate")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlparse(response.location).path, "/login")

        user = app_module.database.fetch_one(
            "SELECT * FROM users WHERE email = ?",
            ("candidate@example.com",),
        )
        self.assertIsNotNone(user)
        stored_password = str(user["password"])
        self.assertNotEqual(stored_password, PASSWORD)
        self.assertTrue(stored_password.startswith("pbkdf2:"))
        self.assertTrue(check_password_hash(stored_password, PASSWORD))

        response = self._login("candidate@example.com")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlparse(response.location).path, "/dashboard")
        with self.client.session_transaction() as flask_session:
            self.assertEqual(flask_session["email"], "candidate@example.com")
            self.assertEqual(flask_session["name"], "Casey Candidate")
            self.assertTrue(flask_session.get("_csrf_token"))

        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Casey Candidate", dashboard.get_data(as_text=True))

    def test_authentication_protects_workflow_routes(self) -> None:
        protected_get_routes = (
            "/dashboard",
            "/interview/new/role",
            "/interview/new/skills",
            "/generate_questions",
            "/interviews/not-an-interview/ready",
            "/interviews/not-an-interview",
            "/interviews/not-an-interview/result",
            "/interviews/not-an-interview/report.pdf",
            "/history",
            "/chart",
        )
        for route in protected_get_routes:
            with self.subTest(method="GET", route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(urlparse(response.location).path, "/login")

        token = self._csrf_token()
        protected_posts = (
            ("/interview/new/role", {"role": "Python Developer"}),
            (
                "/interview/generate",
                {"skills": "Python", "difficulty": "intermediate", "count": "3"},
            ),
            ("/interviews/not-an-interview/submit", {}),
            ("/logout", {}),
        )
        for route, data in protected_posts:
            with self.subTest(method="POST", route=route):
                response = self.client.post(
                    route,
                    data={"_csrf": token, **data},
                    follow_redirects=False,
                )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(urlparse(response.location).path, "/login")

        missing_csrf = self.client.post(
            "/register",
            data={
                "name": "No Token",
                "email": "no-token@example.com",
                "password": PASSWORD,
            },
        )
        self.assertEqual(missing_csrf.status_code, 400)

    def test_end_to_end_text_interview_evaluation_result_and_pdf(self) -> None:
        self._register_and_login(
            "full-flow@example.com",
            name="Full Flow Candidate",
        )

        self._select_role("Python Developer")
        skills_page = self.client.get("/interview/new/skills")
        self.assertEqual(skills_page.status_code, 200)
        self.assertIn("Python Developer", skills_page.get_data(as_text=True))

        with patch.object(
            app_module,
            "generate_ai_questions",
            return_value=DETERMINISTIC_QUESTIONS,
        ) as generation_mock:
            generation = self.client.post(
                "/interview/generate",
                data={
                    "_csrf": self._csrf_token(),
                    "skills": "Python, Flask, SQLite",
                    "difficulty": "intermediate",
                    "count": "3",
                },
                follow_redirects=False,
            )

        self.assertEqual(generation.status_code, 302)
        generation_mock.assert_called_once_with(
            "Python Developer",
            "Python, Flask, SQLite",
            3,
            "intermediate",
        )
        ready_match = re.fullmatch(
            r"/interviews/([^/]+)/ready",
            urlparse(generation.location).path,
        )
        self.assertIsNotNone(ready_match)
        interview_id = ready_match.group(1)

        interview = app_module.database.fetch_one(
            "SELECT * FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(interview["status"], "ready")
        self.assertEqual(interview["source"], "gemini")
        self.assertEqual(interview["user_email"], "full-flow@example.com")

        ready_page = self.client.get(generation.location)
        self.assertEqual(ready_page.status_code, 200)
        self.assertIn("Your questions are ready", ready_page.get_data(as_text=True))

        interview_page = self.client.get(f"/interviews/{interview_id}")
        self.assertEqual(interview_page.status_code, 200)
        interview_html = interview_page.get_data(as_text=True)
        for question in DETERMINISTIC_QUESTIONS:
            self.assertIn(question["question"], interview_html)

        interview = app_module.database.fetch_one(
            "SELECT status FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(interview["status"], "in_progress")

        questions = app_module.database.fetch_all(
            "SELECT * FROM interview_questions WHERE interview_id = ? ORDER BY position",
            (interview_id,),
        )
        answer_data = {"_csrf": self._csrf_token()}
        for question in questions:
            answer_data[f"answer_{question['id']}"] = (
                "I would start with measurement and a reproducible test, explain the "
                "trade-offs, implement a focused change, and verify the result."
            )
            answer_data[f"input_mode_{question['id']}"] = "text"

        with patch.object(
            app_module,
            "evaluate_answers",
            side_effect=deterministic_evaluation,
        ) as evaluation_mock:
            submission = self.client.post(
                f"/interviews/{interview_id}/submit",
                data=answer_data,
                follow_redirects=False,
            )

        self.assertEqual(submission.status_code, 302)
        self.assertEqual(
            urlparse(submission.location).path,
            f"/interviews/{interview_id}/result",
        )
        evaluation_mock.assert_called_once()
        evaluation_role, evaluation_skills, evaluation_items = evaluation_mock.call_args.args
        self.assertEqual(evaluation_role, "Python Developer")
        self.assertEqual(evaluation_skills, "Python, Flask, SQLite")
        self.assertEqual(len(evaluation_items), 3)
        self.assertTrue(all(item["input_mode"] == "text" for item in evaluation_items))

        result_page = self.client.get(submission.location)
        self.assertEqual(result_page.status_code, 200)
        result_html = result_page.get_data(as_text=True)
        self.assertIn("Your feedback report", result_html)
        self.assertIn("82", result_html)
        self.assertIn("Deterministic feedback for question 1.", result_html)
        self.assertIn("Download PDF report", result_html)

        completed = app_module.database.fetch_one(
            "SELECT * FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["evaluation_source"], "gemini")
        self.assertEqual(float(completed["overall_score"]), 82.0)
        stored_answers = app_module.database.fetch_all(
            "SELECT * FROM interview_answers WHERE interview_id = ? ORDER BY position",
            (interview_id,),
        )
        self.assertEqual(len(stored_answers), 3)
        self.assertTrue(all(answer["input_mode"] == "text" for answer in stored_answers))

        pdf_response = self.client.get(f"/interviews/{interview_id}/report.pdf")
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response.mimetype, "application/pdf")
        self.assertTrue(pdf_response.data.startswith(b"%PDF-"))
        content_disposition = pdf_response.headers.get("Content-Disposition", "")
        self.assertIn("attachment", content_disposition)
        self.assertIn("python-developer-interview-report.pdf", content_disposition)

    def test_ai_service_errors_use_the_offline_fallbacks(self) -> None:
        self._register_and_login("fallback@example.com")
        self._select_role("Python Developer")

        with (
            patch.object(
                app_module,
                "generate_ai_questions",
                side_effect=AIServiceError("offline during generation"),
            ),
            patch.object(app_module.LOGGER, "exception"),
        ):
            generation = self.client.post(
                "/interview/generate",
                data={
                    "_csrf": self._csrf_token(),
                    "skills": "Python, Flask, testing",
                    "difficulty": "intermediate",
                    "count": "3",
                },
                follow_redirects=False,
            )
        self.assertEqual(generation.status_code, 302)
        match = re.fullmatch(
            r"/interviews/([^/]+)/ready",
            urlparse(generation.location).path,
        )
        self.assertIsNotNone(match)
        interview_id = match.group(1)

        generated = app_module.database.fetch_one(
            "SELECT source FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(generated["source"], "backup")
        self.client.get(f"/interviews/{interview_id}")
        questions = app_module.database.fetch_all(
            "SELECT * FROM interview_questions WHERE interview_id = ? ORDER BY position",
            (interview_id,),
        )
        submission_data = {"_csrf": self._csrf_token()}
        for question in questions:
            submission_data[f"answer_{question['id']}"] = (
                "I would measure the current Python behaviour, explain the trade-off, "
                "show an example, test edge cases, and verify the result because that "
                "provides evidence that the change solved the original problem."
            )
            submission_data[f"input_mode_{question['id']}"] = "text"

        with (
            patch.object(
                app_module,
                "evaluate_answers",
                side_effect=AIServiceError("offline during evaluation"),
            ),
            patch.object(app_module.LOGGER, "exception"),
        ):
            submission = self.client.post(
                f"/interviews/{interview_id}/submit",
                data=submission_data,
                follow_redirects=False,
            )
        self.assertEqual(submission.status_code, 302)

        completed = app_module.database.fetch_one(
            "SELECT * FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["evaluation_source"], "backup")
        result_page = self.client.get(submission.location)
        self.assertEqual(result_page.status_code, 200)
        self.assertIn("backup coaching rubric", result_page.get_data(as_text=True))

    def test_cross_user_interview_ownership(self) -> None:
        self._register_and_login("owner@example.com", name="Interview Owner")
        interview_id = self._create_ready_interview()

        logout = self.client.post(
            "/logout",
            data={"_csrf": self._csrf_token()},
            follow_redirects=False,
        )
        self.assertEqual(logout.status_code, 302)
        self._register_and_login("other@example.com", name="Other Candidate")

        owner_only_get_routes = (
            f"/interviews/{interview_id}/ready",
            f"/interviews/{interview_id}",
            f"/interviews/{interview_id}/result",
            f"/interviews/{interview_id}/report.pdf",
        )
        for route in owner_only_get_routes:
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 404)

        submit_attempt = self.client.post(
            f"/interviews/{interview_id}/submit",
            data={"_csrf": self._csrf_token()},
        )
        self.assertEqual(submit_attempt.status_code, 404)

        interview = app_module.database.fetch_one(
            "SELECT status, user_email FROM interviews WHERE id = ?",
            (interview_id,),
        )
        self.assertEqual(interview["status"], "ready")
        self.assertEqual(interview["user_email"], "owner@example.com")
        answer_count = app_module.database.fetch_one(
            "SELECT COUNT(*) AS total FROM interview_answers WHERE interview_id = ?",
            (interview_id,),
        )
        self.assertEqual(answer_count["total"], 0)


if __name__ == "__main__":
    unittest.main()
