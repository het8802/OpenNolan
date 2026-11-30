# Gemini Provider Plan

**Status: BUILT — rev 2**

## Intent

Make Claude optional in Mission Control. Keep the existing Claude Agent SDK path,
add an official Google Gemini path with OAuth or API-key authentication, and keep
the editor usable when no AI provider is connected. Gemini must stream output and
call real project/video tools.

Official constraints verified on 2026-11-30:

- Google documents Gemini API OAuth for desktop apps with a Cloud project, the
  Generative Language API enabled, a Desktop OAuth client, and the
  `generative-language.retriever` scope.
- Google documents API keys as the easiest authentication method. Keys belong to
  Cloud projects that own quota and billing.
- Google AI subscription benefits are separate from Gemini API project quota.
  This change never claims AI Plus supplies free or unlimited API access.

## What is broken

1. **Chat startup requires Claude credentials.** `server/app.py:1692` rejects the
   request before selecting an engine, and `server/app.py:819` creates the runner
   only when Claude auth exists. A Gemini-only user cannot use AI chat.
2. **The runner contract is a Claude implementation.** `server/agent_runner.py:44`
   hardcodes a Claude default model, `server/agent_runner.py:49` exposes only
   Claude models, and `server/agent_runner.py:1445` owns the SDK/session/tool loop.
3. **Authentication is Anthropic-specific.** `server/auth.py:260`,
   `server/auth.py:300`, `server/auth.py:429`, and `server/auth.py:475` expose one
   account state and persist Claude credentials through the environment path.
4. **The UI presents Claude as the application gate.** `web/src/App.jsx:297`
   says “Sign in with Claude to get started”; `web/src/App.jsx:141` opens only the
   Claude modal; `web/src/chat/ChatPanel.jsx:232` treats missing Claude auth as the
   only reconnect condition.
5. **Model selection cannot follow the provider.** `web/src/chat/chatUtils.js:6`
   is a static Claude list mirrored by backend constants.
6. **Gemini cannot reach the video pipeline today.** There is no Gemini function
   loop that can read project files, write artifacts, execute approved commands,
   or receive uploaded MP4/MOV content.
7. **Secrets lack a Windows-specific protected store.** Gemini refresh tokens and
   API keys need protection without putting raw values in logs or project files.

## Fix

Add one provider manager with the existing Claude runner behind an adapter and a
new Gemini runner. The server and UI talk to the manager, never directly to a
vendor implementation.

1. Define `AIProvider` and provider/model/status DTOs in
   `lib/providers/base.py`; add `ProviderManager` in
   `lib/providers/manager.py`.
2. Wrap the unchanged `AgentRunner` as `ClaudeProvider`; preserve its SDK,
   streaming events, session resume, confirmations, and current auth endpoints.
3. Add `GeminiProvider` using the official `google-genai` client. Implement an
   explicit function-call loop with `read_workspace_file`, `write_project_file`,
   `list_project_files`, and `run_command`. Reuse the existing sandbox decision
   policy before any command. Emit the same SSE event shapes the chat already
   renders.
4. Persist Gemini conversation history under the project’s hidden `.mc` folder.
   Upload mentioned MP4/MOV files through the Gemini Files API and attach their
   returned URIs to the user turn.
5. Add Google OAuth Desktop + PKCE using Google’s official libraries and scope.
   Enable it only when a Desktop OAuth client config is present. Add API-key
   setup, live model listing, connection test, refresh, disconnect, and revoke.
6. Store Google tokens and Gemini API keys as DPAPI-protected blobs on Windows.
   Keep environment variables as read-only deployment overrides. Never log raw
   credentials.
7. Add `/api/ai/providers` endpoints for status, default selection, models,
   OAuth, API key, test, and disconnect. Keep legacy `/api/auth/*` endpoints as a
   Claude compatibility surface.
8. Add an AI Providers settings modal. Show Google OAuth, Gemini API, Claude,
   default-provider selection, account/status/error information, and cost links.
   Replace the Claude gate with an optional “connect AI” notice; project creation,
   editor, assets, preview, and export remain available with no provider.
9. Make chat submit provider + model. The provider manager switches engines
   without changing project files. A provider-specific session may restart, but
   the project and timeline stay intact.

## Deliberately not building

- **No Gemini Web cookie/session reuse, Gemini CLI token extraction, or private
  endpoint emulation.** Reconsider only if Google publishes a supported API.
- **No claim that Google AI Plus pays for Gemini API usage.** Reconsider only if
  Google publishes an explicit entitlement bridge for third-party apps.
- **No automatic billing activation.** Reconsider only after a separate user
  opt-in design and billing API review.
- **No rewrite of the Claude runner.** Its 3,000-line safety/session behavior is
  retained behind an adapter. Reconsider after both providers share stable tests.
- **No new video editor implementation.** Gemini calls the existing project files,
  tools, renderers, and export path. Reconsider only for a provider-independent
  editor defect.

## Steps and verification

1. Add provider contracts/manager and failing routing tests in
   `tests/contracts/test_ai_providers.py`; verify Gemini-only, Claude-only, local,
   provider switch, model validation, and no-project-loss cases.
2. Add protected credential storage and failing tests in
   `tests/contracts/test_google_credentials.py`; verify ciphertext-at-rest,
   round-trip, delete, environment override, and log redaction.
3. Add Google auth/config endpoints and failing tests in
   `tests/contracts/test_google_auth.py`; verify OAuth availability, PKCE start,
   callback completion, refresh, revoke, API-key test, model filtering, quota and
   auth error classification.
4. Add Gemini runner and failing tests in
   `tests/contracts/test_gemini_runner.py`; use a fake official client to verify
   streaming text, function calls, session persistence, timeout, quota feedback,
   mentioned-video upload, and a real edit to `artifacts/edit_decisions.json`.
5. Wire `server/app.py` to the manager and update agent endpoint tests; verify no
   AI still returns a provider-neutral 503 while every non-AI editor endpoint
   remains available.
6. Add the AI Providers modal and frontend tests; verify default selection,
   disabled OAuth without client config, API-key connection test, account state,
   cost copy, and editor access with zero providers.
7. Update dependencies, examples, packaging, and Windows setup documentation.
8. Run targeted pytest/vitest, `python -m pytest tests/contracts`, web build,
   repository FULL and smoke gates where Windows supports them, then a manual
   provider test only when credentials are available.

## Risk register

| Risk | Mitigation | Proof |
|---|---|---|
| Gemini tool call escapes the workspace | Reuse path containment and command policy; project writes only | Tool security tests |
| OAuth is confused with AI Plus entitlement | UI/API copy names Cloud project quota and billing | Auth/UI tests + official links |
| Refresh token leaks | DPAPI storage, redacted errors, no credential telemetry | Credential/log tests |
| Function loop runs forever | Per-turn deadline and maximum function rounds | Timeout/round-limit tests |
| Provider switch corrupts Claude session | Separate provider session stores; project files are shared | Switch test |
| Gemini edits chat but not timeline | Integration test asserts the artifact changes on disk | Gemini runner integration test |
| Existing editor regresses | No AI gate on editor routes; web build and editor tests | Existing suites + smoke |
| Live model names change | Query provider, filter `generateContent`, cache briefly | Model-list tests |
| Windows repo wrapper remains broken | Record baseline; run equivalent pytest/npm commands directly | Test report |
| Agent command exposes a credential | Strip secret environment variables and block credential files | Security test |

## Review rounds

| Round | Finding | Resolution |
|---|---|---|
| 1 | Orca and Claude CLI are unavailable on this host | Review could not be dispatched; recorded as a process blocker. Self-review retained the provider boundary, removed any editor rewrite, and added explicit tool/security and entitlement tests. |

Implementation and verification evidence is recorded in [verification.md](verification.md).
