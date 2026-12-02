# ByteXL Nimbus deployment preparation

Deployment is not performed: Nimbus credentials and the target project/environment were not provided.

## Runtime

- Python 3.10+ recommended; install `backend/requirements.txt`.
- Run `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}` from `backend`.
- Set `DATABASE_URL` to a persistent SQLite volume for a single instance or a managed PostgreSQL URL for multi-instance deployment.
- Set `CORS_ORIGINS` to the exact frontend origin.
- Configure one or more of `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` only when approved.
- Set provider model environment variables and verified per-provider pricing before publishing cost estimates.
- Mount persistent writable storage for SQLite if used. Back up the current database before migrating.
- Place the frontend static build behind HTTPS and point `VITE_API_URL` at the API origin.

## Before public launch

Add authentication and role checks to `/api/admin/usage`, rate limiting, secret management, database migration tooling, provider budget enforcement, monitoring, and a retailer connector with documented authorization. The current API is an academic project backend and must not be exposed publicly without those controls.
