<!-- @scry.entry
id: design.scenecraft-box-setup-guide~d6b5ee3c
kind: design
status: active
weight: 0.8
tags: ["topic:scenecraft", "scenecraft", "topic:setup", "setup", "topic:deploy", "deploy", "scope:scenecraft-engine", "systemd", "cloudflare-tunnel"]
summary: >
  How SceneCraft (scenecraft-engine backend plus scenecraft frontend) was
  installed and run on the reflect box without API keys: venv install,
  two systemd user services bound to 127.0.0.1, one public hostname on
  the existing Cloudflare tunnel with SceneCraft's own login, and the
  code fixes the April code needed, and the 2026-12-30 TanStack Start
  XSS upgrade (GHSA-qx66-fv34-fjm8, react-start 1.168.61). Every command was run on 2026-12-19
  unless marked untested. Since 2026-12-21 both services are stopped
  and their unit files removed, by the originator's order; the first
  section says where the files are and how to put them back. Also:
  scenecraft down, scenecraft stopped, services removed, 502,
  systemd-units-removed-2026-12-21, scenecraft setup, install scenecraft,
  run scenecraft on the box, scenecraft-engine install, scenecraft
  systemd, scenecraft tunnel, scenecraft login, bootstrap admin, vite
  proxy, SCENECRAFT_PROXY_BACKEND, scenecraft.admin_password, react-start
  upgrade, reflected XSS, scenecraft lockfile.
rationale: >
  The engine README is stale (describes an older tool) and the April code
  predates the engine's auth, so a future agent re-installing SceneCraft
  needs the working sequence and the fixes in one place.
applies: >
  installing SceneCraft, restarting or debugging the SceneCraft services,
  moving SceneCraft to another box, adding a SceneCraft hostname,
  upgrading TanStack Start or auditing the SceneCraft frontends
seeded_questions:
  - "How do I run SceneCraft on the box?"
  - "Where do the SceneCraft services live and what ports?"
  - "scenecraft engine install without api keys"
  - "Why does the SceneCraft frontend need a vite proxy and session gate?"
  - "Is the TanStack Start XSS fixed in SceneCraft?"
@scry.entry.end -->

# SceneCraft on the reflect box (no API keys)

## 0. Current state: off since 2026-12-21, on purpose

SceneCraft is not running on the box, and nothing starts it at boot.
The originator ordered this by voice on 2026-12-21 ("Stop them both and
remove the service that starts them. We need some CPU back."). A
control session carried it out at 10:24 to 10:26 UTC: it stopped and
disabled `scenecraft-engine` and `scenecraft-frontend` and moved both
unit files to `~/.scenecraft/systemd-units-removed-2026-12-21/`.

Checked on 2026-12-24: nothing listens on 3400, 8890 or 8891, systemd
knows neither unit, and the public URL answers 502 because its tunnel
route still points at port 3400. Code, venv, `node_modules` and
`~/.scenecraft/projects` are untouched.

Do not start SceneCraft again unless the originator asks for it. A dead
port here is the intended state, not a fault to repair. The rest of
this guide describes the setup as it ran from 2026-12-19 to 2026-12-21.

To put the services back when the originator asks (untested, these
commands were not run):

    export XDG_RUNTIME_DIR=/run/user/$(id -u)
    cp ~/.scenecraft/systemd-units-removed-2026-12-21/scenecraft-*.service \
       ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now scenecraft-engine scenecraft-frontend

The headless husk of the scenecraft-prism project (engine on
127.0.0.1:8990 and 8991, frontend on 127.0.0.1:3410, started by
`husk/start.sh` in that repo) is a second copy of the same two
processes. It has no service, so it does not survive a reboot. Start it
for the length of a test and stop it with `husk/stop.sh` afterwards.

### TanStack Start security fix (2026-12-30)

Both frontends, `scenecraft` (`box-setup`, commit 05dd536) and
`scenecraft-prism` (`master`, commit af2c7ab), had a critical reflected
XSS (GHSA-qx66-fv34-fjm8). Both now use react-start 1.168.61, and their
`dev` and `start` scripts bind 127.0.0.1. `node_modules` is reinstalled
in both checkouts. Neither commit was pushed on 2026-12-30.

Checked: both build; the unit tests fail the same way before and after
(21 in `scenecraft`, 16 in `scenecraft-prism`); a harmless marker sent
to the GET server functions of a built preview is no longer echoed.
Not checked: signing in, loading a project and playing the timeline
against the engine. Do that when the services are put back.

react-start 1.169.0 and later need Vite 8, so this stays on 1.168.

## Layout

Two repos. This setup was built on a branch `box-setup` in each. As of
2026-12-30 the frontend checkout is on `box-setup`, and the engine
checkout is on `chat-model-sonnet-5-5`, which contains its `box-setup`.

| part     | path                                          | listens         |
|----------|-----------------------------------------------|-----------------|
| engine   | `~/.acp/projects/scenecraft-engine` (`.venv`) | 127.0.0.1:8890 (HTTP), 127.0.0.1:8891 (WebSocket) |
| frontend | `~/.acp/projects/scenecraft` (`node_modules`) | 127.0.0.1:3400  |
| projects | `~/.scenecraft/projects`                      |                 |

Public URL: `https://scenecraft-prmichaelsen.reflecttech.ai` (one
label under `reflecttech.ai`, so the free universal certificate
covers it; a name under `prmichaelsen.reflecttech.ai` would not be).

## 1. Engine

    cd ~/.acp/projects/scenecraft-engine
    uv venv --python 3.12 .venv
    uv pip install --python .venv/bin/python -e .

Base install, plus `google-genai` and `Pillow` (the `[google]` extra)
for Google image and video generation:

    uv pip install --python .venv/bin/python "google-genai>=1.0.0" Pillow

For AI chat, keyframe and transition text, and audio intelligence, add
the `[ai]` extra (`anthropic`, `mcp`):

    uv pip install --python .venv/bin/python "anthropic>=0.30.0" "mcp>=1.0.0"

## 2. First login

The admin user is created from env at engine start when no user exists.
The secrets are `scenecraft.admin_email` and `scenecraft.admin_password`
(`reflect secret ls`). Changing the secrets later does not change the
login: the bootstrap runs only while no email user exists. To apply new
values, update the admin row (`users` table in the server DB under the
projects dir: `email`, `password_hash` from `scenecraft.auth.hash_password`)
and clear its `auth_sessions`, or use `scenecraft users`. The service passes them with `reflect secret
exec`, so the values never appear in a unit file or log.

## 3. Services

`~/.config/systemd/user/scenecraft-engine.service` runs

    reflect secret exec SCENECRAFT_BOOTSTRAP_ADMIN_EMAIL=scenecraft.admin_email \
      SCENECRAFT_BOOTSTRAP_ADMIN_PASSWORD=scenecraft.admin_password -- \
      .venv/bin/scenecraft server --host 127.0.0.1 --port 8890 \
      --work-dir /home/prmichaelsen/.scenecraft/projects

`~/.config/systemd/user/scenecraft-frontend.service` runs
`node node_modules/vite/bin/vite.js dev --port 3400 --host 127.0.0.1`
(not `npm run dev`, whose script binds all interfaces) with
environment:

    VITE_SCENECRAFT_API_URL=https://scenecraft-prmichaelsen.reflecttech.ai
    VITE_SCENECRAFT_WS_URL=wss://scenecraft-prmichaelsen.reflecttech.ai/sc-ws
    SCENECRAFT_PROXY_BACKEND=http://127.0.0.1:8890
    SCENECRAFT_PROXY_WS_PORT=8891
    SCENECRAFT_ALLOWED_HOSTS=scenecraft-prmichaelsen.reflecttech.ai

Both have `Restart=always`. Control with
`XDG_RUNTIME_DIR=/run/user/1000 systemctl --user restart scenecraft-engine`.
Both came back within seconds after `kill -9`.

## 4. Public route

- Tunnel `ab075e8e-957c-4718-8e39-0afbdd5d98b4` (token-managed, the
  dashboard's tunnel): ingress rule `scenecraft-prmichaelsen.reflecttech.ai`
  to `http://127.0.0.1:3400`, placed before the 404 catch-all.
- DNS: proxied CNAME to `<tunnel id>.cfargotunnel.com`.
- Worker route `scenecraft-prmichaelsen.reflecttech.ai/*` with no
  script. Without it the zone's `*.reflecttech.ai/*` route serves the
  dashboard worker instead of the tunnel.

Login is SceneCraft's own (cookie session). The frontend's vite config
puts everything on one origin: `/api`, `/auth`, `/oauth` proxy to the
engine, `/sc-ws` forwards WebSockets only for a valid session, and a
session gate redirects HTML requests and refuses `/_serverFn` calls
without one. Logged out you reach `/login` and the static assets only.

## 5. Code fixes (branch `box-setup`)

Engine:
- `pyproject.toml`: declare `PyJWT` (imported at load by `vcs/auth.py`).
- `api/routers/pool.py`, `mix_render.py`: `_log` import fixes (uploads
  failed with 500).
- `files.py`, `keyframes.py`, `transitions.py`: routers had no
  `current_user` dependency, so project files and keyframe/transition
  writes were open to anonymous requests. All 192 documented routes now
  return 401 anonymously except login, logout and the OAuth callback.

Frontend:
- `vite.config.ts`: the proxy, WebSocket gate, session gate, per-request
  cookie forwarding for server-side fetches, and `SCENECRAFT_ALLOWED_HOSTS`.
  The April server functions call the engine with no credentials, so
  without this every page 401s once the engine has auth.

## 5b. Google key and backend (added 2026-12-19)

The service's `reflect secret exec` line also passes
`GOOGLE_API_KEY=scenecraft.gemini_key` (an AI Studio key), and the unit
sets `Environment=SCENECRAFT_GOOGLE_BACKEND=aistudio`. Restart with
`XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user restart
scenecraft-engine`.

`SCENECRAFT_GOOGLE_BACKEND` is `aistudio` (API key) or `vertex` (ADC
plus `GOOGLE_CLOUD_PROJECT`). Unset, it is `aistudio` when
`GOOGLE_API_KEY` is set and `vertex` otherwise. Code:
`make_google_client()` in `src/scenecraft/render/google_video.py`.
`SCENECRAFT_VEO_MODEL` overrides the Veo model id.

Checked 2026-12-19: with this key, `models.list` shows Gemini image
models and `gemini-omni-1.2-flash`, and no Veo model; `models.get` on
five Veo ids returns 404. Google's docs say the Veo 3.1 preview models
on the Gemini API shut down on 2026-10-22. So video generation through
SceneCraft's Veo code does not work on AI Studio. Image generation
(`gemini-2.5-flash-image`) was not run.

## 6. What works and what does not

Checked: login and logout, project create, pool upload of video and
WAV, audio track and clip, timeline playback at 390x844 and 1440x900,
chat WebSocket connects, `bounce-upload` accepts a WAV.

Not checked or needs keys: AI chat, Imagen/Veo generation, music,
foley, transcription. The in-editor bounce is an AI-chat round trip, so
only the upload endpoint was exercised. Video on the timeline (keyframe
and transition rendering) was not exercised. There is no `/health`
route; any unauthenticated path returns 401.

The editor layout on a phone is the desktop dock layout squeezed to
390px; it works but is cramped.

## 5c. Anthropic key and chat model (added 2026-12-19)

The service's `reflect secret exec` line also passes
`ANTHROPIC_API_KEY=scenecraft.anthropic_key`. Without it chat answers
"ANTHROPIC_API_KEY not configured on server".

The April code named `claude-sonnet-4-20250514`, which Anthropic retired
on 2026-06-15 (chat got a 404). All seven call sites now name
`claude-sonnet-5-5`, on branch `chat-model-sonnet-5-5`.

Checked 2026-12-19: one chat message over `ws://127.0.0.1:8891/ws/chat/smoketest`
got the reply "pong". Keyframe text, transition text and audio
intelligence use the same key and model; they were not run.

## 5d. Replicate key and keyframe images (added 2026-12-19)

The service's `reflect secret exec` line also passes
`REPLICATE_API_TOKEN=replicate.api_token`. This turns on keyframe image
generation on the default model `replicate/nano-banana-2` (stylize,
refine, candidates). The secret is the token the postcards track uses;
never print it.

Install the client into the engine venv: `uv pip install --python
.venv/bin/python replicate` (the `replicate` extra in `pyproject.toml`).
Restart the engine after the unit file change (`systemctl --user
daemon-reload && systemctl --user restart scenecraft-engine`; in a
non-login shell set `XDG_RUNTIME_DIR=/run/user/$(id -u)` first).

Checked 2026-12-19: on project `smoketest`, a keyframe with a source
image and a prompt, `POST /api/projects/smoketest/generate-keyframe-candidates`
with `{"keyframeId": ..., "count": 4}` wrote four 1376x768 PNGs in
about 12 seconds. Replicate showed four `google/nano-banana-2`
predictions at 1K; at the $0.067 per image listed on the model page,
that is about $0.27 (the invoice was not checked).

Prompt-only keyframes (`"freeform": true`, no source image) read the
project setting `image_backend`. Since 2026-12-19 it defaults to
`replicate/nano-banana-2`, for new and existing projects that never set
it. A project that sets `image_backend` to `google` still gets Imagen,
which fails with an AI Studio key ("only supported in Gemini Enterprise
Agent Platform mode"). Keyframe jobs make 3 attempts (waits of 5 and 10
seconds) and then fail with "Image generation failed after 3 attempts:
<error>"; the editor shows that text under the Candidates buttons.
Checked live: one prompt-only keyframe completed on the default in
about 10 seconds, and a project set to `google` failed after the
bounded attempts.

The session cookie is `Secure`, so a script over plain http must send
the cookie header itself (Python's cookie jar drops it).

## 8. Video models

Video generation defaults to Gemini Omni 1.2 Flash
(`omni/gemini-omni-1.2-flash`, AI Studio, uses `GOOGLE_API_KEY`). Omni
refuses `generateContent`; the client in
`src/scenecraft/render/omni_video.py` calls
`POST /v1beta/interactions` with a `video` response format. Minimum
length is 3 seconds; the engine clamps to 3-15. Price per second of
output (Google's page, read 2026-12-19): $0.023 at 360p, $0.07 at
720p. The engine asks for 720p; set `SCENECRAFT_OMNI_RESOLUTION=360p`
in the unit environment for cheap testing.

`GET /api/video-models` lists the models this box can call, and
`POST /generate-transition-candidates` takes an optional `videoModel`
(one of those ids) and `textOnly: true` (prompt only, no keyframe;
Omni only). A model that is not listed is refused with 400, not
swapped. Veo is not listed: Google shut it down on AI Studio on
2026-10-22; Veo on Vertex appears only with
`SCENECRAFT_GOOGLE_BACKEND=vertex` and `GOOGLE_CLOUD_PROJECT` set
(untested here), Runway only with `RUNWAY_API_KEY` (not set here).
A project's `video_backend` setting is used only when it names a
listed model; the old default `google` no longer selects anything.

A failed clip fails the job with the provider's error text. Omni
retries only 429 and 5xx, three tries in all.

Checked 2026-12-19 through `POST /generate-transition-candidates` on
`smoketest` at 360p, 4 seconds: one `textOnly` clip and one
`noEndFrame` (image-to-video from a keyframe) clip, each about 15
seconds, about $0.09 each by the price page. Two-frame transitions
(start and end image sent together) were not run live.
