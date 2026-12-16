# Contributing to SolutionPilot

Thank you for your interest in contributing to **SolutionPilot**!

## Development Setup

### Prerequisites
- Docker Desktop (or Docker Engine + Docker Compose)
- Python 3.12+ (for local backend checks)
- Node.js 22+ (for local frontend development)

### Quick Local Run
```bash
cp .env.example .env
# Optionally set DEEPSEEK_API_KEY or LLM_API_KEY (without a key, the app runs in deterministic offline mode)
docker compose up -d --build
```

## Coding & Architecture Guidelines

Please review [`CLAUDE.md`](CLAUDE.md) before making changes:
- **Backend**: Keep HTTP routes thin (`backend/app/api/routes/`), place business logic in `backend/app/services/`, and store LLM prompts as versioned Markdown files under `backend/app/prompts/`.
- **Frontend**: Use shadcn/ui primitives and semantic CSS variables so both light and dark modes stay crisp.
- **Database changes**: Always include an Alembic migration under `backend/alembic/versions/`.
- **No secrets**: Never commit `.env`, API keys, customer materials, or personal credentials.

## Verification Before Opening a PR

```bash
# Backend
cd backend
python -m ruff check app tests
python -m mypy app
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/solutionpilot_test \
  BCRYPT_ROUNDS=4 python -m pytest -q

# Frontend
cd frontend
npx tsc --noEmit
npx eslint src --max-warnings 0
npm test -- --run
npm run build
```

## Submitting Changes

1. Fork the repository and create a clean feature branch (`feat/...` or `fix/...`).
2. Keep commits focused with clear messages.
3. Open a Pull Request describing the motivation, behavior changes, and verification steps.
