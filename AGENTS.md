# SolutionPilot Contributor & Agent Guide

- Main branch `master` tracks the **SolutionPilot** AI Solutions Engineering Workbench baseline (OpenAI-compatible LLM client defaulting to DeepSeek, covering requirement intake & review → solution blueprint & layered architecture diagram → AI design / review / PoC / delivery plan → client-ready DOCX/PDF export).
- Local stack runs via root `docker-compose.yml` (`http://localhost:3101`, services: `db / backend / frontend / nginx`). Rebuild images after code edits with `docker compose up -d --build backend frontend`.
- Engineering architecture, dependency boundaries, verification commands, and change guardrails are documented in `CLAUDE.md`.
- Always run backend (`ruff`, `mypy`, `pytest`) and frontend (`tsc`, `eslint`, `vitest`, `next build`) checks before opening a PR. Never commit `.env` or real API keys.
