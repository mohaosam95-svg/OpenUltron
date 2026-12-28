# FreeLLM gateway setup

ULTRON supports FreeLLM as an OpenAI-compatible gateway for the voice/brain provider.

1. Start your FreeLLM gateway and confirm its OpenAI-compatible API is reachable at `/v1`.
2. In ULTRON Settings → API Keys, save the gateway's unified API key under **FreeLLM**.
3. Set `ULTRON_API_BASE` to the gateway base URL including `/v1` for the voice/brain provider (default: `http://127.0.0.1:3000/v1`). For the general cloud model engine, set `FREELLM_BASE_URL` to the same URL (same default).
4. Set `ULTRON_PROVIDER=freellm` for the voice/brain provider. For the general cloud engine, select a model ID with the `freellm/` prefix, such as `freellm/free-fast` or `freellm/auto`.
5. Optionally set `ULTRON_BRAIN_MODEL` to a model ID exposed by the gateway. The default gateway alias is `free-fast`.

The key is stored using the same owner-local owner-only permission-restricted cloud-key storage path as other provider keys; it is never returned to the frontend. A gateway running on another device must be reachable from the ULTRON server, not merely from the browser.

FreeLLM is an external gateway and is not bundled or automatically started by ULTRON. Provider availability, model names, quotas and free-tier terms are controlled by the gateway and upstream providers. Test the gateway itself before relying on it for production work.

The gateway's OpenAI-compatible API and `/v1` base URL are documented in the FreeLLM quickstart: https://freellms.vercel.app/quickstart/
