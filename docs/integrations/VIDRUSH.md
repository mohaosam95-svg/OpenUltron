# VidRush MCP connection

ULTRON can connect to the official VidRush remote MCP server and expose its live tools to Brain and Studio.

## Endpoint and OAuth

- Default MCP endpoint: `https://mcp.vidrush.ai/mcp`.
- Optional endpoint override: `OPENJARVIS_VIDRUSH_MCP_URL`. Only HTTPS endpoints are accepted.
- Configure `OPENJARVIS_PUBLIC_URL` as the externally reachable HTTPS origin of the ULTRON server when the server is remote. The OAuth redirect callback must be reachable by the user's browser and the VidRush authorization server.
- OAuth credentials are stored in the dedicated VidRush token store, encrypted at rest. The VidRush store key is separate from Drive Memory and Phone MCP credentials.

Open Studio → VidRush → Connect, sign in to the intended VidRush account, and approve the OAuth consent. ULTRON then discovers the MCP tool catalog. Disconnecting removes the local VidRush token state.

## Official tool surface and action policy

The current official MCP documentation describes five tools: read the Brand Profile, list models, add a file, start a video, and check progress. It does not expose YouTube uploading. The MCP connection starts and tracks VidRush projects; final editing and export may still happen in the VidRush editor.

- Read-only discovery, model/brand lookup and progress checks may run without approval.
- The official `start_video` tool uses a quote-first, two-phase flow. ULTRON's first call obtains the latest draft and credit quote only. It displays the quote and asks the user. Only after an explicit yes does ULTRON make the second call, using the approval and quote/draft identifier fields present in the live tool schema.
- If the live tool schema does not expose a second-phase approval field or quote/draft identifier, ULTRON stops and does not start production.
- File uploads and any other write tools require explicit confirmation. Unknown or ambiguous writes are blocked pending approval.
- A changed draft or quote requires a new confirmation. Never reuse an earlier approval for a changed price, model, workspace or draft.
- Never claim a job started or completed unless VidRush returns a successful result and a verifiable job/resource identifier.

VidRush account access and credits are separate from OpenAI/ChatGPT billing. Connecting OAuth does not itself start a generation job. The native ULTRON audiovisual Studio remains a separate production workflow and does not require VidRush.

Official documentation: https://docs.vidrush.ai/docs/mcp
