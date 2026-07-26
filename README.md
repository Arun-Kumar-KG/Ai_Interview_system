# InterviewPilot AI

InterviewPilot AI is a Flask application that runs a complete AI mock-interview
workflow:

1. Sign in or create an account.
2. Choose a target job role.
3. Enter skills, difficulty, and question count.
4. Generate a tailored interview with Gemini.
5. Answer one question at a time by text or browser voice transcription.
6. Receive Gemini scoring and coaching for every answer.
7. Review the overall score, performance chart, strengths, and improvements.
8. Download a personalized PDF interview report.

## Local setup

Python 3.11 or newer and MySQL 8 are supported. MySQL is optional: when it is
not available, the app automatically creates a local SQLite database under
`instance/`.

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add a Gemini API key to `.env`, then start the app:

```powershell
python app.py
```

Open `http://127.0.0.1:5000`. The database tables are created automatically.

## Configuration

- `GEMINI_API_KEY` enables live question generation and answer evaluation.
- `GEMINI_MODEL` defaults to the verified `gemini-3.1-flash-lite` model, with
  `gemini-3.5-flash` available as a Gemini-to-Gemini fallback.
- `DB_ENGINE=auto` uses the existing MySQL project database when available and
  falls back to SQLite otherwise. Set it explicitly to `mysql` or `sqlite` when
  needed.
- `ALLOW_AI_FALLBACK=true` keeps the practice flow usable if Gemini is
  temporarily unavailable and clearly labels backup-rubric results.
- `ADMIN_USERNAME` and `ADMIN_PASSWORD` can seed an initial admin account.

For production, set a strong `FLASK_SECRET_KEY`, enable secure cookies behind
HTTPS, disable debug mode, and run with a production WSGI server such as
Waitress.

```powershell
waitress-serve --listen=127.0.0.1:5000 app:app
```
