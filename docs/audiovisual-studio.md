# Ultron Studio

Ultron Studio is an independent audiovisual workspace built into OpenUltron. It does not connect to VidRush and does not require a VidRush account, API key, or MCP server.

## Requirements

- OpenUltron server with its normal inference engine configured for script and scene planning.
- `OPENAI_API_KEY` configured on the server for original image generation. The key stays server-side and is never returned to the browser.
- Optional `OPENAI_IMAGE_MODEL` to select an image model; the default is `gpt-image-2.6-sunburst`.
- FFmpeg available on the server PATH to animate generated stills and render the final MP4.
- Writable studio data directory. Set `OPENJARVIS_STUDIO_DIR` to override the default `~/.openjarvis/studio`.

The OpenAI Images API is billed separately from a ChatGPT subscription. A server key and sufficient API billing/permissions are required for live image generation.

## Create and organize videos

1. Open **Studio** in the Ultron sidebar.
2. Select a saved category or create one. Default categories are Islamic videos, entertainment, and documentaries.
3. Set the category's audio policy:
   - **Nasheed only:** prioritize authorized nasheeds, recitation, and ambience.
   - **No music:** request voice, recitation, or environmental sound only.
   - **Music allowed:** music can be considered where appropriate.
   - **Contextual:** choose sound based on the content.
4. Create a project and describe the subject, audience, tone, language, and target format.
5. Generate and review the script. Save it, then generate the editable scene plan.
6. Generate original still images and MP4 camera-motion clips for the scenes. Generated assets are stored in the project's media library and added to its timeline.
7. Review the timeline, durations, audio mix, and fades. Render the MP4.

Generated stills are original AI artwork. Current motion clips use FFmpeg camera movement (Ken Burns zoom) applied to each still; this is not yet a full text-to-video model generating arbitrary continuous footage.

## Search and select audio independently

The audio library can search and preview Wikimedia Commons audio without creating a project first. To import a track into a project, open or create the target project and choose **Guardar en proyecto**.

The importer re-checks the file and Commons metadata before downloading. It accepts supported audio formats from Wikimedia's upload host, caps imports at 30 MB, and allows only public-domain/CC0, CC BY, or CC BY-SA licences that permit reuse and editing. Non-commercial (NC) and no-derivatives (ND) licences are excluded. Creator, licence, attribution, and source-page metadata are saved with the asset.

A search result is not a guarantee that its musical or religious content matches the category. Preview the audio and review the source licence and attribution before publishing. Category policies guide suggestions and editorial choices; users remain responsible for selecting suitable audio.

## Rendering and publishing

The renderer combines timeline assets into an MP4, normalizes video dimensions, mixes selected audio, and applies volume and fade controls. FFmpeg and FFprobe are required for relevant render paths.

The publishing agenda currently stores local publication plans, including timezone-aware scheduling, rescheduling, and cancellation. A queued item is **not** a remote post. YouTube, Instagram, TikTok, and Facebook publication require their official OAuth and upload adapters; until those are configured and confirmed, Studio must not report a post as published.

## API

The router is mounted at `/v1/studio`. It exposes category and project management, script/scene planning, image generation, independent audio search/import, project timeline updates, rendering, asset access, and local publication scheduling. The generated-image endpoint requires a configured server image client and FFmpeg.
