# OpenUltron web preview (no APK)

Use the browser preview to test the interface, ECC retrieval, managed agents,
and backend tools without downloading or installing an APK.

## Requirements

- Node.js 22.22 or newer and npm 11.19.
- Python 3.11–3.13 and \`uv\`.
- A configured inference provider/model. The backend uses normal Ultron
  configuration and environment variables; never put API keys in frontend source.

## Start the full local preview

Clone with the pinned ECC submodule, or initialize it in an existing checkout:

\`\`\`bash
git clone --recurse-submodules https://github.com/mohaosam95-svg/OpenUltron.git
cd OpenUltron
git submodule update --init --recursive
uv sync --extra server --extra inference-cloud
cd frontend
npm ci
npm run dev:web
\`\`\`

Open **http://127.0.0.1:5173** in the browser on the same computer that runs
the preview. The launcher starts the Ultron API on port 8000 and Vite on port
5173; Vite proxies \`/v1\`, \`/api\`, and \`/health\` to that local API. Stop both
processes with Ctrl+C.

If the backend already runs separately, use \`npm run dev\` in \`frontend\`;
the Vite proxy defaults to \`http://localhost:8000\`.

## Serve the built web app

\`\`\`bash
cd frontend
npm ci
npm run build
cd ..
uv run --extra server ultron serve --host 127.0.0.1 --port 8000
\`\`\`

Then open **http://127.0.0.1:8000**. FastAPI serves the built UI and API
from one origin.

## Browser-preview limits

The web preview exercises the UI, inference backend, managed/background
agents, MCP tool discovery, and task-relevant ECC. It does not provide
Android MediaProjection screen capture or AccessibilityService gestures.
Those still require the native Android app and Android's user permissions.

Keep the preview bound to \`127.0.0.1\`; do not expose it publicly without
authentication, allowed origins, and phone-pairing/security controls.
