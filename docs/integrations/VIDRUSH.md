# VidRush MCP connection

ULTRON can connect to the official VidRush remote MCP server and expose its live tools to Brain and Studio.

## Endpoint and OAuth

- Default MCP endpoint: `https://mcp.vidrush.ai/mcp`.
- Optional endpoint override: `OPENJARVIS_VIDRUSH_MCP_URL`. Only HTTPS endpoints are accepted.
- Configure `OPENJARVIS_PUBLIC_URL` as the externally reachable HTTPS origin of the ULTRON server when the server is remote. The OAuth redirect callback must be reachable by the user's browser and the VidRush authorization server.
- OAuth credentials are stored in the dedicated VidRush token store, encrypted at rest. The VidRush store key is separate from Drive Memory and Phone MCP credentials.

Open Studio → VidRush → Connect, sign in to the intended VidRush account, and approve the OAuth consent. ULTRON then discovers the MCP tool catalog. Disconnecting removes the local VidRush token state.

## Action policy

- Public/read-only discovery, model/brand lookup, status checks, and free draft/quote preparation may run without production approval when the live tool name and metadata identify them as preparation/read operations.
- Starting production, rendering, publishing, deleting, uploading files, and unknown or ambiguous writes require an explicit confirmation in the ULTRON conversation.
- Before a production action, ULTRON must show the exact draft, selected workspace, model/settings and latest price/credit quote. A confirmation applies only to that exact operation and quote; a changed quote or operation requires a new confirmation.
- The server-side `/call` endpoint enforces the same approval flag; the UI or agent cannot bypass it by directly invoking a tool.
- Never claim a job started or completed unless VidRush returns a successful result and a verifiable job/resource identifier.

VidRush account access and credits are separate from OpenAI/ChatGPT billing. Connecting OAuth does not itself start a generation job. The native ULTRON audiovisual Studio remains a separate production workflow and does not require VidRush.
