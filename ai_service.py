"""Gemini question generation and answer evaluation services."""

from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


LOGGER = logging.getLogger(__name__)

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
_configured_fallbacks = os.getenv(
    "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash"
)
MODEL_CANDIDATES = list(
    dict.fromkeys(
        [MODEL_NAME]
        + [model.strip() for model in _configured_fallbacks.split(",") if model.strip()]
    )
)


class AIServiceError(RuntimeError):
    """Raised when Gemini cannot return a safe, valid structured response."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InterviewQuestion(StrictModel):
    question: str = Field(min_length=8, max_length=500)
    competency: str = Field(min_length=2, max_length=100)
    difficulty: Literal["beginner", "intermediate", "advanced"]
    question_type: Literal["conceptual", "practical", "behavioral"]
    key_points: list[str] = Field(min_length=2, max_length=6)


class QuestionSet(StrictModel):
    questions: list[InterviewQuestion] = Field(min_length=1, max_length=10)


class AnswerEvaluation(StrictModel):
    position: int = Field(ge=1, le=10)
    score: int = Field(
        ge=0,
        le=100,
        description="Total of accuracy, relevance, clarity, and completeness.",
    )
    accuracy: int = Field(
        ge=0,
        le=40,
        description="Technical or factual correctness on a 0 to 40 scale.",
    )
    relevance: int = Field(
        ge=0,
        le=25,
        description="How directly the answer addresses the question on a 0 to 25 scale.",
    )
    clarity: int = Field(
        ge=0,
        le=20,
        description="Structure and communication quality on a 0 to 20 scale.",
    )
    completeness: int = Field(
        ge=0,
        le=15,
        description="Coverage of the expected key points on a 0 to 15 scale.",
    )
    feedback: str = Field(min_length=8, max_length=900)
    strengths: list[str] = Field(min_length=1, max_length=3)
    improvements: list[str] = Field(min_length=1, max_length=3)
    sample_answer: str = Field(min_length=8, max_length=1500)


class EvaluationReport(StrictModel):
    evaluations: list[AnswerEvaluation] = Field(min_length=1, max_length=10)
    summary: str = Field(min_length=15, max_length=1200)
    top_strengths: list[str] = Field(min_length=1, max_length=5)
    priority_improvements: list[str] = Field(min_length=1, max_length=5)
    readiness: Literal[
        "Building foundations",
        "Developing",
        "Interview ready",
        "Strong candidate",
    ]


def _gemini_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise AIServiceError("Gemini is not configured")

    try:
        from google import genai
        from google.genai import types

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=60_000,
                retry_options=types.HttpRetryOptions(attempts=2),
            ),
        )
    except Exception as error:  # Import/configuration failures are normalized here.
        raise AIServiceError("Gemini could not be initialized") from error


def _structured_response(prompt: str, schema: dict) -> str:
    client = _gemini_client()
    from google.genai import types

    config_fields = getattr(types.GenerateContentConfig, "model_fields", {})
    if "response_format" in config_fields:
        config = types.GenerateContentConfig(
            response_format={
                "text": {
                    "mime_type": "application/json",
                    "schema": schema,
                }
            }
        )
    else:
        # google-genai 2.11 and earlier expose the structured-output fields
        # directly. Keeping this branch makes the app work across both SDK
        # configuration shapes.
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=schema,
        )
    last_error: Exception | None = None
    for model in MODEL_CANDIDATES:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            text = getattr(response, "text", None)
            if text and text.strip():
                return text.strip()
            last_error = AIServiceError("Gemini returned an empty response")
        except Exception as error:
            last_error = error
            code = getattr(error, "code", None)
            LOGGER.warning("Gemini model %s could not complete the request.", model)
            # Authentication and request-shape failures will not be fixed by
            # switching models. Availability, timeout, quota, and not-found
            # errors can still recover on the next configured Gemini model.
            if code in {400, 401, 403}:
                break

    raise AIServiceError("Gemini request failed") from last_error


def generate_questions(
    role: str, skills: str, count: int, difficulty: str
) -> list[dict]:
    prompt = f"""
You are creating a focused mock interview for a candidate.

Job role: {role}
Candidate skills: {skills}
Difficulty: {difficulty}
Question count: {count}

Create exactly {count} distinct interview questions. Cover the candidate's listed
skills, mix conceptual understanding with practical problem-solving, and include
at most one behavioral question. Keep each question direct enough to answer in
about two minutes. For each question, provide a concise competency label and two
to six key points that a strong answer should cover. Do not ask for sensitive or
personal information.
""".strip()

    try:
        result = QuestionSet.model_validate_json(
            _structured_response(prompt, QuestionSet.model_json_schema())
        )
    except (ValidationError, ValueError, json.JSONDecodeError) as error:
        raise AIServiceError("Gemini returned invalid interview questions") from error

    if len(result.questions) != count:
        raise AIServiceError("Gemini returned an unexpected question count")

    return [question.model_dump() for question in result.questions]


def evaluate_answers(
    role: str, skills: str, questions_and_answers: list[dict]
) -> dict:
    candidate_payload = [
        {
            "position": item["position"],
            "question": item["question"],
            "competency": item["competency"],
            "expected_key_points": item["key_points"],
            "candidate_answer": item["answer"],
        }
        for item in questions_and_answers
    ]

    prompt = f"""
Act as a fair, constructive interview evaluator.

Target job role: {role}
Candidate skills: {skills}

Evaluate every answer in the supplied data independently. Score technical or
factual accuracy from 0-40, relevance from 0-25, clarity from 0-20, and
completeness from 0-15. The total score must equal the four dimension scores.
Do not reward unsupported confidence or unnecessary length. Give specific,
actionable feedback and a concise example of a stronger answer. Then summarize
the full interview, identify repeated strengths and priority improvements, and
select a realistic readiness level.

Use the full scoring ranges consistently. For accuracy, 0 means incorrect or
empty, 20 means partly correct, 32 means mostly correct, and 40 means excellent.
For relevance, use 0 / 12 / 20 / 25 at those same quality anchors. For clarity,
use 0 / 10 / 16 / 20. For completeness, use 0 / 7 / 12 / 15. Reserve scores
below 20 overall for empty, nonsensical, or fundamentally incorrect answers.

Interview data:
{json.dumps(candidate_payload, ensure_ascii=False)}
""".strip()

    try:
        report = EvaluationReport.model_validate_json(
            _structured_response(prompt, EvaluationReport.model_json_schema())
        )
    except (ValidationError, ValueError, json.JSONDecodeError) as error:
        raise AIServiceError("Gemini returned an invalid evaluation") from error

    expected_positions = {item["position"] for item in questions_and_answers}
    returned_positions = {item.position for item in report.evaluations}
    if len(report.evaluations) != len(questions_and_answers) or (
        returned_positions != expected_positions
    ):
        raise AIServiceError("Gemini returned an incomplete evaluation")

    data = report.model_dump()
    for evaluation in data["evaluations"]:
        evaluation["score"] = (
            evaluation["accuracy"]
            + evaluation["relevance"]
            + evaluation["clarity"]
            + evaluation["completeness"]
        )
    data["evaluations"].sort(key=lambda item: item["position"])
    return data


def _skill_terms(skills: str) -> list[str]:
    terms = [
        term.strip()
        for term in re.split(r"[,;/|]", skills)
        if len(term.strip()) >= 2
    ]
    return terms[:8] or ["core concepts", "problem solving"]


def fallback_questions(
    role: str, skills: str, count: int, difficulty: str
) -> list[dict]:
    """Create deterministic backup questions when Gemini is temporarily offline."""
    terms = _skill_terms(skills)
    primary = terms[0]
    secondary = terms[1] if len(terms) > 1 else "problem solving"
    templates = [
        (
            f"Explain the core principles of {primary} and where you would use them as a {role}.",
            primary,
            "conceptual",
            [primary, "trade-offs", "real-world use"],
        ),
        (
            f"Describe how you would build a small feature using {primary} and {secondary} from planning through testing.",
            "Solution design",
            "practical",
            [primary, secondary, "testing", "clear steps"],
        ),
        (
            f"A {primary} implementation is slow or unreliable. How would you investigate and improve it?",
            "Debugging",
            "practical",
            ["measurement", "root cause", primary, "validation"],
        ),
        (
            f"Compare two approaches you could use for a common {role} task. What trade-offs would guide your choice?",
            "Technical judgment",
            "conceptual",
            ["alternatives", "trade-offs", "requirements", "decision"],
        ),
        (
            f"Tell me about a time you had to learn a new tool quickly. How would that experience help you succeed as a {role}?",
            "Learning agility",
            "behavioral",
            ["situation", "action", "result", "reflection"],
        ),
        (
            f"How would you test and validate work involving {secondary} before releasing it?",
            "Quality assurance",
            "practical",
            [secondary, "test cases", "edge cases", "monitoring"],
        ),
        (
            f"What security or data-quality risks should a {role} consider when working with {primary}?",
            "Risk awareness",
            "conceptual",
            ["security", "data quality", "prevention", primary],
        ),
        (
            f"How would you explain a complex {primary} decision to a non-technical teammate?",
            "Communication",
            "behavioral",
            ["audience", "plain language", "example", "confirmation"],
        ),
        (
            f"Design a maintainable solution that uses {primary}. Which components would you separate and why?",
            "Maintainability",
            "practical",
            ["separation of concerns", primary, "interfaces", "testing"],
        ),
        (
            f"Which recent project best demonstrates your {secondary} skills, and what would you improve if you rebuilt it?",
            "Self-evaluation",
            "behavioral",
            ["context", secondary, "result", "improvement"],
        ),
    ]
    normalized_difficulty = (
        difficulty if difficulty in {"beginner", "intermediate", "advanced"} else "intermediate"
    )
    return [
        {
            "question": template[0],
            "competency": template[1],
            "difficulty": normalized_difficulty,
            "question_type": template[2],
            "key_points": template[3],
        }
        for template in templates[:count]
    ]


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-zA-Z0-9+#.-]{2,}", text.lower())
        if token not in {"the", "and", "that", "with", "from", "this", "would"}
    }


def fallback_evaluation(
    role: str, skills: str, questions_and_answers: list[dict]
) -> dict:
    """Transparent backup rubric used only when the Gemini API cannot respond."""
    evaluations: list[dict] = []
    all_strengths: list[str] = []
    all_improvements: list[str] = []
    skill_tokens = _tokens(skills)

    for item in questions_and_answers:
        answer = item["answer"].strip()
        answer_tokens = _tokens(answer)
        key_tokens = _tokens(" ".join(item["key_points"]))
        coverage = len(answer_tokens & key_tokens) / max(1, len(key_tokens))
        skill_relevance = min(1.0, len(answer_tokens & skill_tokens) / max(1, len(skill_tokens)))
        word_count = len(answer.split())

        accuracy = min(40, round(12 + 24 * coverage + (4 if word_count >= 55 else 0)))
        relevance = min(25, round(8 + 10 * coverage + 7 * skill_relevance))
        clarity = min(
            20,
            7
            + (5 if word_count >= 25 else 2)
            + (4 if any(mark in answer for mark in ".;:") else 1)
            + (4 if word_count <= 220 else 1),
        )
        completeness = min(
            15,
            4
            + (5 if word_count >= 45 else 2)
            + (3 if any(term in answer.lower() for term in ("example", "because", "result")) else 0)
            + round(3 * coverage),
        )
        score = accuracy + relevance + clarity + completeness

        strengths = []
        if word_count >= 35:
            strengths.append("The answer includes useful supporting detail.")
        if coverage >= 0.25:
            strengths.append("It addresses relevant concepts from the question.")
        if any(term in answer.lower() for term in ("example", "project", "result")):
            strengths.append("It connects the explanation to an example or outcome.")
        if not strengths:
            strengths.append("The answer makes a direct attempt at the question.")

        improvements = []
        if coverage < 0.35:
            improvements.append(
                "Cover more of the core concepts and explain why each one matters."
            )
        if word_count < 35:
            improvements.append("Add a concrete example and describe the result.")
        if not any(term in answer.lower() for term in ("because", "therefore", "trade-off")):
            improvements.append("Make the reasoning and trade-offs more explicit.")
        if not improvements:
            improvements.append("Make the conclusion shorter and more decisive.")

        key_point_text = ", ".join(item["key_points"][:3])
        sample_answer = (
            f"I would start by clarifying the goal and constraints. For this question, "
            f"the key areas are {key_point_text}. I would explain the approach step by "
            "step, identify the main trade-off, and close with a concrete example and "
            "the result I would measure."
        )
        feedback = (
            f"This answer shows a workable foundation for {item['competency']}. "
            f"Its strongest aspect is {strengths[0].lower()} To improve it, "
            f"{improvements[0].lower()}"
        )

        evaluations.append(
            {
                "position": item["position"],
                "score": score,
                "accuracy": accuracy,
                "relevance": relevance,
                "clarity": clarity,
                "completeness": completeness,
                "feedback": feedback,
                "strengths": strengths[:3],
                "improvements": improvements[:3],
                "sample_answer": sample_answer,
            }
        )
        all_strengths.extend(strengths)
        all_improvements.extend(improvements)

    average = round(sum(item["score"] for item in evaluations) / len(evaluations))
    if average >= 85:
        readiness = "Strong candidate"
    elif average >= 70:
        readiness = "Interview ready"
    elif average >= 50:
        readiness = "Developing"
    else:
        readiness = "Building foundations"

    common_strengths = [item for item, _ in Counter(all_strengths).most_common(4)]
    common_improvements = [
        item for item, _ in Counter(all_improvements).most_common(4)
    ]
    summary = (
        f"The candidate achieved an estimated score of {average}/100 for the {role} "
        f"practice interview. The responses show {readiness.lower()} preparation. "
        "Use the question-by-question coaching below to make future answers more "
        "specific, evidence-based, and complete."
    )
    return {
        "evaluations": evaluations,
        "summary": summary,
        "top_strengths": common_strengths or ["Direct engagement with the questions."],
        "priority_improvements": common_improvements
        or ["Add more concrete evidence and outcomes."],
        "readiness": readiness,
    }
