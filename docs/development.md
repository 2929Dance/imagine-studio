# Development

## Backend

```bash
cd backend
uv run pytest -q
uv run python tools/smoke.py
uv run python tools/demo.py
```

## Frontend

```bash
cd frontend
npm ci
npm run lint
npx tsc -b
npx vite build
```

## Docker render image

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Published Runpod images are built and pushed to GHCR through `.github/workflows/publish-runpod.yml`. A manual workflow_dispatch can publish a custom tag; publishing a GitHub Release also publishes semantic-version and `latest` tags. Vast.ai uses this same image; the publish checklist is in [`deploy/vast/README.md`](../deploy/vast/README.md).
