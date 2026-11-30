# Gemini Provider Architecture

**Status: IN PROGRESS**

Reasoning and risks: [plan.md](plan.md)

## Today

```text
┌─ React chat ───────────────────────────────────────────────┐
│ POST /api/projects/{id}/chat                              │
│ { message, thread_id, model: "claude-opus-4-8" }         │
└───────────────────────────┬────────────────────────────────┘
                            ▼
              server/app.py:1692  auth_configured()
                    ├─ false → 503 Claude setup text
                    └─ true
                            ▼
              server/app.py:1749  runner.run_turn()
                            ▼
         ╔════════════════════════════════════════╗
         ║ AgentRunner             :1445          ║
         ║ Claude Agent SDK + Claude session      ║
         ╚═══════════════════╤════════════════════╝
                             ▼
       Claude built-ins + mc tools             :1521-1837
         ├─ read/write project and repo files
         ├─ run commands and media tools
         ├─ render and store assets
         └─ stream assistant/tool/result events
                             ▼
         projects/{id}/artifacts/edit_decisions.json
                             ▼
                    existing video renderer

★ DIVERGENCE — `server/app.py:1692`
  Claude credential present  → full AI editing path
  Claude credential absent   → chat stops before any provider choice

The manual editor remains separate and can still open project files.
```

## After

```text
┌─ React chat ───────────────────────────────────────────────┐
│ POST /api/projects/{id}/chat                              │
│ { message, thread_id, provider, model }                   │
└───────────────────────────┬────────────────────────────────┘
                            ▼
               ProviderManager selects configured provider
          ┌─────────────────┼──────────────────┐
          ▼                 ▼                  ▼
┌─ Gemini OAuth ───┐ ┌─ Gemini API key ─┐ ┌─ Claude ─────────┐
│ Google desktop   │ │ Cloud project key│ │ existing SDK     │
│ OAuth + PKCE     │ │ explicit BYOK    │ │ adapter          │
└────────┬─────────┘ └────────┬─────────┘ └────────┬─────────┘
         └────────────────────┼────────────────────┘
                              ▼
════════ ALL CONFIGURED AI ROUTES CONVERGE HERE — AIProvider ════════
                              ▼
             stream text/tool/result events to existing SSE
                              ▼
        ┌─ provider-neutral project boundary ───────────────┐
        │ read_workspace_file → repo guide and skills       │
        │ list_project_files → project inventory            │
        │ write_project_file → project only                 │
        │ run_command → existing sandbox/confirm policy     │
        └─────────────────────┬──────────────────────────────┘
                              ▼
         projects/{id}/artifacts/edit_decisions.json
                              ▼
════════ ALL PROVIDERS USE THE SAME TOOLS, TIMELINE, AND RENDERER ═══
                              ▼
                    preview / export final.mp4

No provider configured → chat returns provider-neutral guidance;
dashboard, assets, Studio editor, preview, and export stay available.
```

## Google credential flow

```text
AI Providers → Sign in with Google
      │
      ├─ no Desktop client config → button disabled + setup link
      └─ configured
             ▼
 system browser → Google authorize endpoint → loopback callback
             │                 invalid state/code → stop, store nothing
             ▼
       PKCE token exchange
             ▼
 Windows DPAPI protects access + refresh token before disk write
             ▼
 model list / connection test uses the Generative Language API
             │
             ├─ 401/403 → reconnect/permission feedback
             ├─ 429 → quota feedback; no billing change
             └─ success → provider selectable

Disconnect → revoke best-effort → delete protected credential → reset runner
```

## Surface

| File | Change |
|---|---|
| `lib/providers/base.py` | Provider protocol and shared DTOs |
| `lib/providers/manager.py` | Selection, routing, default provider |
| `lib/providers/claude.py` | Existing runner adapter |
| `lib/providers/gemini.py` | Gemini stream/function/session loop |
| `server/google_auth.py` | OAuth, API key, models, test, revoke |
| `server/credential_store.py` | DPAPI protected secret persistence |
| `server/app.py` | Provider endpoints and chat routing |
| `web/src/ai/AIProvidersModal.jsx` | Settings UI |
| `web/src/App.jsx` | Remove Claude gate; open provider settings |
| `web/src/chat/*` | Dynamic provider/model selection |

Deliberately untouched: timeline components, preview renderer, video tool
implementations, pipeline manifests, artifact schemas, and export encoding.

## Build order

1. Provider protocol and manager tests.
2. DPAPI store and Google auth tests.
3. Gemini streaming/function/session tests.
4. Server routing and compatibility endpoints.
5. Provider UI and dynamic model tests.
6. Full contract tests, web build, smoke, and credentialed manual checks.

The provider split is upstream of the timeline. Once a provider can read, write,
and run approved tools, all video behavior converges on existing artifacts and
renderers. Project continuity comes from disk, so changing providers does not
move or translate project data.
