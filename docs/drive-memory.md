# Supabase Google Drive Memory MCP

OpenUltron can connect to the existing Supabase Edge Function
`ultron-memory-mcp`. The function is the authority for the user's existing
multi-account Google Drive pool; OpenUltron does not receive Google refresh
tokens, Google client secrets or the Supabase service-role key.

## Connection

The default endpoint is:

```text
https://faqfipofrexhbyhycjfq.supabase.co/functions/v1/ultron-memory-mcp
```

Override it with `OPENJARVIS_DRIVE_MEMORY_MCP_URL` if the project or function
URL changes.

For remote OAuth, configure `OPENJARVIS_PUBLIC_URL` as the public HTTPS origin
of the OpenUltron server and forward this callback to FastAPI. Without it, the
connector falls back to a local browser callback, which is not suitable for a
headless remote server:

```text
/v1/studio/drive-memory/oauth/callback
```

Then open **Studio → Memoria en Google Drive → Conectar Drive Memory** and
complete Supabase OAuth as the superadministrator. The authorization is
state-bound. The callback is the only unauthenticated connector route; status
and tool calls still require the OpenUltron API key.

The Supabase function uses `withOAuthProtectedResource()` and
`withSupabase({ auth: "user" })`. Its Edge Function gateway has
`verify_jwt=false` so OAuth discovery can reach the function; authentication
and superadmin authorization are enforced inside the function middleware and
handler. Do not replace this with an unauthenticated service-role endpoint.

Supabase OAuth 2.1, dynamic client registration, asymmetric signing and the
production consent page must be enabled/deployed before the OAuth round-trip
can be considered verified. A deployed Edge Function alone does not prove
that OAuth is ready.

## Existing Drive pool

The function refreshes the existing connected Drive accounts, enforces the
excluded-account rule, reads quota data and selects the connected account with
the most free space for a new archive. It does not mirror files across
accounts. The pool supports up to ten configured provider slots.

The live tools are:

- `drive_pool_status`: account count and quota information.
- `drive_memory_list`: list files in the dedicated OpenUltron Memory folder.
- `drive_memory_read`: read a file from that folder.
- `drive_memory_archive`: append a new immutable snapshot to the account with
  the most free space.

## Privacy and approval

- The Google Drive refresh tokens remain encrypted in Supabase and are used
  only by the Edge Function.
- The OpenUltron OAuth token/client registration is encrypted locally with
  Fernet. Set a stable `OPENJARVIS_DRIVE_MEMORY_STORE_KEY` in the server's
  secret environment so tokens remain readable after redeploys; otherwise the
  server generates an owner-only key under `~/.openjarvis/drive-memory/`.
- Only the superadministrator can access the pool.
- The archive operation is append-only, limited to 2 MiB, and requires explicit
  approval in OpenUltron/Open-sky before it runs.
- The Edge Function rejects credential-like content. The agent must not archive
  passwords, API keys, private keys or raw private conversations.
- This is not automatic memory synchronization. The agent may prepare a
  curated summary when requested, but the user must approve each archive.

## Verification checklist

- [ ] Supabase OAuth 2.1 and dynamic client registration are enabled.
- [ ] The production consent page is deployed and the superadmin can sign in.
- [ ] OpenUltron's public HTTPS callback receives the state-bound OAuth response.
- [ ] The live tool catalog contains the four expected Drive Memory tools.
- [ ] `drive_pool_status` reports the existing connected accounts and quotas.
- [ ] `drive_memory_list` and `drive_memory_read` can read an existing archive.
- [ ] `drive_memory_archive` is blocked without approval and succeeds only
      after explicit approval.
- [ ] The new file is present in the correct account and the pool quota refreshes.
