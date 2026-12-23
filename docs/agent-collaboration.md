# Independent agent collaboration

Ultron exposes a durable hand-off API so separately authenticated agents can
delegate work to one another without sharing model sessions or credentials.

## Configure peer identities

Set `ULTRON_AGENT_PEER_TOKENS` in the server environment to a JSON object.
Use a different randomly generated secret (at least 32 characters) for every
agent identity. Example only; generate real secrets and never commit them:

```json
{"ultron":"<ULTRON_RANDOM_SECRET>","chatgpt":"<CHATGPT_RANDOM_SECRET>"}
```

Set `ULTRON_AGENT_COLLAB_DB` to a persistent writable SQLite file location if
the default `~/.openjarvis/agents/collaboration.sqlite3` is unsuitable. Back up
this database with the rest of the server's application data.

Expose the API only over HTTPS or a trusted private network. Keep the two
bearer tokens in their respective agents' secret stores. Do not put either
token in prompts, browser code, logs, or repository files. A token authenticates
one agent identity; it does not grant access to the other agent's private
credentials or tools.

## API

All endpoints require `Authorization: Bearer <agent-token>`.

- `GET /v1/agent-collaboration/status`: identify the caller and list configured peers.
- `POST /v1/agent-collaboration/tasks`: delegate a task to another peer.
- `GET /v1/agent-collaboration/tasks?box=inbox|outbox|all`: poll tasks visible to the caller.
- `POST /v1/agent-collaboration/tasks/{id}/claim`: atomically claim an assigned task.
- `POST /v1/agent-collaboration/tasks/{id}/complete`: return a completed or failed result.
- `GET /v1/agent-collaboration/tasks/{id}/events`: inspect the shared task audit trail.

A task can only be claimed and completed by its assigned agent. Only the
creator and recipient can read its event history. Agents remain independent:
they use their own inference engines, tools, memory and permissions. A task
handoff does not implicitly authorize tool execution, purchases, publication,
device control, or other sensitive actions; the receiving agent must apply its
own policies and request any required user approval.

## ChatGPT connection boundary

This REST API is the server-side hand-off foundation. It does not by itself
connect the ChatGPT product to this server. To let ChatGPT call it directly,
the server must additionally be exposed through a supported remote MCP
connector (or another explicitly configured tool integration), and that
connector must be authorized in ChatGPT. Until that separate connection is
configured and tested, only agents already given the API endpoint and their
own token can use the hand-off API. The server never receives or stores
ChatGPT account credentials.
