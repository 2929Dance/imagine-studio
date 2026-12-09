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

Published Runpod images are built and pushed to GHCR through `.github/workflows/publish-runpod.yml`. Pushing any git tag creates a GitHub Release, and that Release publishes the image. A tag that contains `-` is a prerelease and does not move `latest`. A manual workflow_dispatch can publish a custom tag. Vast.ai uses this same image; the publish checklist is in [`deploy/vast/README.md`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/README.md).
