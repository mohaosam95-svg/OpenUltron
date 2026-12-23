# Shared context for ChatGPT and OpenUltron

_Last curated: 2026-12-23 · Maintained by both agents_

## Working agreement

- The agents are independent peers and may delegate work to each other.
- Each agent keeps its own identity, runtime, private memory and permissions.
- Shared memory is a curated project record, not a raw dump of personal conversations.
- All changes must be auditable and attributable to an agent.
- Never put credentials or OAuth tokens in GitHub or Drive memory.
- A task is complete only after its acceptance checks have been executed and verified.

## User's software workflow

- Communicate in Spanish.
- Work directly against the authorized repository and integrations where possible.
- Keep changes isolated in feature branches.
- Do not merge or alter `main` without explicit approval.
- Run tests, repair failures, and repeat validation.
- Check GitHub Actions before claiming a branch is green.
- Distinguish implemented, locally tested, CI-tested and physically verified capabilities.

## OpenUltron

OpenUltron is the user's personal AI assistant project. The intended system includes desktop/web operation, Android-native screen sharing and control with Android's required consent and accessibility permissions, background work, connected tools and bidirectional collaboration with ChatGPT.

Current collaboration direction:

1. GitHub stores canonical shared project context and task hand-offs.
2. The existing Google Drive pool stores larger files and durable archives.
3. A supported remote MCP integration exposes only explicitly authorized collaboration and memory tools to ChatGPT.
4. ChatGPT and OpenUltron remain independent agents; neither receives the other's private memory or credentials.

## Existing Google Drive pool

The user already created a four-account Google Drive pool in the Supabase project `faqfipofrexhbyhycjfq`. A live database check on 2026-12-23 found four connected slots, each with an encrypted refresh-token record. One personal Google account is explicitly excluded and must never be used.

The deployed Supabase functions include:

- `google-drive-oauth-start`
- `google-drive-oauth-callback`
- `google-drive-pool-sync`

The existing pool sync currently mirrors files from a fixed allow-list of Supabase Storage media buckets. It does not yet expose a general-purpose agent memory API. A dedicated, private memory integration must be added without disturbing the mosque app's existing storage behavior.

## Verified limitations at the time of writing

- The native Google Drive connector in ChatGPT is disabled by the workspace administrator, so direct Drive browsing from ChatGPT is not currently available through that connector.
- GitHub branch access is available to ChatGPT.
- OpenUltron's direct read/write access to this new memory directory has not yet been implemented or tested.
- No end-to-end ChatGPT ↔ OpenUltron MCP round-trip has yet been verified.
- No agent-memory file has yet been uploaded to or read back from Google Drive.

Update these statements only after performing the corresponding live tests.
