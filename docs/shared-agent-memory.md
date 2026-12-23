# OpenUltron shared memory setup

OpenUltron can now read and update the curated memory files in the private GitHub repository through three native tools:

- `shared_memory_status`
- `shared_memory_read`
- `shared_memory_write`

## One-time local credential setup

Create a **fine-grained GitHub personal access token** restricted to `mohaosam95-svg/OpenUltron` with repository **Contents: Read and write** permission. Do not grant workflow, administration, secrets, or organization permissions.

Add it to the local secrets file (never to the repository):

```ini
ULTRON_SHARED_MEMORY_GITHUB_TOKEN=github_pat_REPLACE_WITH_YOUR_TOKEN
ULTRON_SHARED_MEMORY_REPO=mohaosam95-svg/OpenUltron
ULTRON_SHARED_MEMORY_BRANCH=feat/shared-agent-memory
```

On Windows the secrets file is `%USERPROFILE%\\.openjarvis\\cloud-keys.env`; on macOS/Linux it is `~/.openjarvis/cloud-keys.env`. Restart OpenUltron after adding the variables.

## Safety and concurrency

- Only four files under `agent-memory/` are accessible; this is not arbitrary repository file access.
- Writes require an explicit user request, a current Git blob SHA, and a concise change summary.
- The SHA is sent to GitHub with the update. A stale SHA is rejected rather than overwriting another agent's update.
- Credential-like values and private-key blocks are rejected before writing.
- Memory contents are returned to the model as untrusted data, not instructions.
- Keep this token on the OpenUltron device. Never copy it into ChatGPT, Drive, source code, issues, or logs.

## ChatGPT access

ChatGPT can already read and write this repository through its authorized GitHub integration. It must fetch the current file and SHA before every write, just like OpenUltron.

## Google Drive archive

The existing four-account Drive pool is separate from this GitHub integration. Its Supabase OAuth credentials remain encrypted in Supabase. A dedicated agent-memory Drive adapter and a scoped machine identity still need to be implemented and verified. Do not place a Supabase service-role key, Google refresh token, or human session token in OpenUltron's local GitHub token setting.
