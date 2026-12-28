# FreeLLM gateway setup

ULTRON supports [FreeLLM](https://github.com/Devansh-365/freellm), an OpenAI-compatible gateway that routes requests to the upstream providers you enable in FreeLLM.

## Configure the gateway

1. Deploy or start FreeLLM separately. Its documented local API base is `http://localhost:3000/v1`.
2. Configure upstream provider keys (for example Groq, Gemini, NVIDIA NIM, Cloudflare or OpenRouter) in FreeLLM's own `.env` or dashboard. Those are not ULTRON API keys.
3. For the general cloud model engine, set `FREELLM_BASE_URL` to the gateway base URL and optionally `FREELLM_ENABLED=true`. The engine then exposes `freellm/free-fast`, `freellm/free-smart` and `freellm/free`.
4. For the voice/brain provider, set `ULTRON_PROVIDER=freellm`; optionally set `ULTRON_API_BASE` if the gateway is not at the default local URL.
5. Optionally set `ULTRON_BRAIN_MODEL=free-fast` or another model exposed by the gateway.

The standard FreeLLM quickstart uses `api_key="unused"`; ULTRON does the same when `FREELLM_API_KEY` is not set. Save a value under **Settings → API Keys → FreeLLM** only if you have enabled authentication on your own gateway. The gateway token is optional.

FreeLLM is not bundled or automatically started by ULTRON. A gateway on another device must be reachable from the ULTRON server, not merely from the browser. Confirm that the gateway is running before selecting a FreeLLM model.

## Privacy and billing

FreeLLM is a router, not a single model provider. Your prompt is forwarded to whichever upstream provider its routing policy selects. Data retention and training terms differ by provider; review those terms and enable only providers suitable for the data you send. FreeLLM's documentation notes that some free-tier providers may retain or train on prompts.

ULTRON does not include upstream provider credits or API keys. Usage limits, availability, free-tier rules and provider selection are controlled by your FreeLLM deployment.

Official setup and API compatibility: https://freellms.vercel.app/quickstart/
