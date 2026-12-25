# Runbook: Config and Environment Errors

## Symptoms

- `KeyError: 'DATABASE_URL'` or another uppercase setting name
- `ValueError: Missing required environment variable: WANDB_API_KEY`
- Docker Compose warning: `The "REDIS_URL" variable is not set`
- Configuration validation fails at startup or inside a CI job.
- An application works locally with `.env` but fails in Docker, GitHub Actions, or a fresh shell.

## Triage

1. Find the exact variable name in the traceback or configuration validator output.
2. Compare the variable across local `.env`, Docker Compose `environment` / `env_file`, GitHub Actions `env`, and deployment secrets.
3. Check for missing values passed into containers, typos in variable names, and empty strings being treated as set values.
4. Confirm the config loader reads the expected prefix and does not silently default security-sensitive values.

## Common Fixes

- Add the missing key to the environment configuration and pass it explicitly to the container.
- In Docker Compose, reference required variables without a silent blank fallback, for example `${DATABASE_URL:?DATABASE_URL is required}`.
- In GitHub Actions, expose the value through `env:` or job-level secrets rather than inline shell interpolation.
- Validate configuration once at startup with a Pydantic settings model and fail fast with a clear error.
- Load local development values from `.env` via `pydantic-settings` or `python-dotenv`; never commit real secrets.
- Provide safe test defaults only in test fixtures, not in production code paths.

## Verification

Run the failing application, container, or test again with the variable present. Confirm startup validation succeeds and a request or command that depends on the setting completes successfully.
