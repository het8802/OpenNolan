# Gemini Provider Verification

**Status: BUILT**

## Delivered behavior

- Claude Agent SDK remains available through `ClaudeProvider` with its existing
  auth, re-auth, session, streaming, confirmation, media, and render behavior.
- Gemini uses the official `google-genai` SDK for streaming, Files API uploads,
  function calling, live model listing, and a minimal connection-test request.
- Google Desktop OAuth uses Authorization Code + PKCE, the documented Gemini
  scope, browser consent, a loopback callback, logout, and best-effort revoke.
- Gemini API keys and Google OAuth credentials are protected with Windows DPAPI.
- Local mode leaves projects, uploads, Studio, preview, and manual export usable.
- Provider sessions are stored separately in each chat thread. Project files and
  the timeline remain shared when the user switches providers.
- Gemini calls the existing project, media, asset, and shared render tools. The
  function-call integration test writes a real `edit_decisions.json` artifact.
- Agent subprocesses do not inherit secret environment variables, credential
  files cannot be read, and raw tool exceptions are not sent back to the model.

## Test evidence

| Check | Result |
|---|---|
| Gemini/provider/auth/thread focused Python suite | PASS: 44 tests |
| Legacy auth compatibility after full-suite finding | PASS: 9 tests |
| Frontend Vitest suite | PASS: 426 tests |
| Frontend production build | PASS |
| Ruff across `server`, `lib`, `tools`, `scripts`, `tests` | PASS |
| Gemini function declarations serialize in official SDK | PASS |
| Native Windows DPAPI round-trip and ciphertext-at-rest | PASS |
| Full direct Python suite with FFmpeg added to process PATH | 2317 passed, 51 failed, 23 skipped, 1 xfailed |
| `scripts/dev test fast` / `full` | BLOCKED: Windows wrapper selects the Microsoft Store `python3` alias |
| `scripts/dev smoke` | BLOCKED: Windows wrapper cannot spawn its npm command |

One of the 51 full-suite failures was a legacy injected-runner auth regression
introduced by this branch. It was fixed and its focused test now passes. The
remaining failures are existing Windows/POSIX assumptions: slash formats,
symlink privileges, POSIX-only paths, timezone APIs, shell command discovery,
and FFmpeg lavfi path parsing on Windows.

Vitest prints existing jsdom canvas warnings while still passing all tests.

## Live-service limits

The machine has no Gemini API key, Google OAuth client, or Claude credential in
the process environment. Therefore these checks could not be claimed:

- live Google consent and token exchange,
- live Gemini model response or quota behavior,
- a credentialed Gemini-driven TikTok production and final MP4 export.

The connection endpoint now makes a real minimal `generateContent` call when a
credential is configured. OAuth and Gemini request paths are covered with fake
official clients; tool calling is covered with a fake streaming client and real
project-disk mutation.

## Google AI Plus

Google documents Gemini API quota and billing against a Google Cloud project.
It does not document Google AI Plus as granting free or unlimited third-party
Gemini API access through OAuth. OpenNolan treats Google user authentication and
Gemini API quota as separate concerns and does not enable billing.

Official references:

- https://ai.google.dev/gemini-api/docs/oauth
- https://ai.google.dev/gemini-api/docs/api-key
- https://ai.google.dev/gemini-api/docs/billing
- https://ai.google.dev/gemini-api/docs/pricing
- https://developers.google.com/identity/protocols/oauth2/native-app

## Process limitations

Opposite-provider review could not be dispatched because Orca/Claude review
infrastructure is unavailable on this host. A review request should be retried
from the trusted coordinator against the final commit SHA.
