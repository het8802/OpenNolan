# Google Gemini on Windows

## Gemini API key

1. Open [Google AI Studio API keys](https://aistudio.google.com/apikey).
2. Create or select a Google Cloud project and create a Gemini API key.
3. In OpenNolan, open **AI Providers**, paste the key under **Gemini API**,
   then choose **Test connection**.
4. Choose **Google Gemini** as the default provider.

OpenNolan protects a key entered in the UI with Windows DPAPI. You can instead
set `GEMINI_API_KEY` or `GOOGLE_API_KEY` before starting the app. Environment
variables override the protected local value.

**Test connection** lists the models available to the project and sends one
minimal `generateContent` request to the first model. It can consume a small
amount of quota. Removing the API key does not sign out a Google account.

Google documents a free Gemini API tier for eligible models and projects. Paid
tiers belong to the Google Cloud billing account linked to the API project.
OpenNolan never enables billing automatically. See the official
[Gemini API billing guide](https://aistudio.google.com/docs/billing) and
[pricing](https://aistudio.google.com/docs/pricing).

## Sign in with Google

Google supports OAuth for the Gemini API, but the application still needs its
own Google Cloud project and Desktop OAuth client:

1. Enable the **Generative Language API** in Google Cloud.
2. Configure the OAuth consent screen.
3. Create an OAuth client with application type **Desktop app**.
4. Set these before starting OpenNolan:

```powershell
$env:GOOGLE_OAUTH_CLIENT_ID = "your-client-id.apps.googleusercontent.com"
$env:GOOGLE_OAUTH_CLIENT_SECRET = "your-desktop-client-secret"
```

5. Open **AI Providers** and choose **Sign in with Google**. OpenNolan uses the
   system browser, a loopback callback, Authorization Code, and PKCE. It never
   asks for a Google password and never reads Gemini Web cookies.

The Google button stays disabled until the Desktop OAuth client is configured.
Tokens entered through this flow are protected by Windows DPAPI. Signing out
attempts Google token revocation and removes only the OAuth credential. It does
not remove a separately configured Gemini API key.

Official references:

- [Gemini API OAuth](https://ai.google.dev/gemini-api/docs/oauth)
- [OAuth for desktop apps and PKCE](https://developers.google.com/identity/protocols/oauth2/native-app)

## Google AI Plus limitation

Google AI Plus is a consumer subscription for Google AI product benefits. The
Gemini API documentation assigns API quota and billing to a Google Cloud
project. Google does not document a third-party OAuth entitlement that converts
AI Plus into free or unlimited Gemini API usage. OpenNolan therefore reports
Google sign-in and Gemini API quota as separate concerns and makes no AI Plus
entitlement claim.

Google sign-in identifies the user and grants the documented Gemini API OAuth
scope. API quota and billing still belong to the associated Google Cloud
project. These are separate from consumer Google AI subscription benefits.

## Local mode

With no AI provider connected, projects, uploads, timeline editing, preview,
audio controls, and export remain available. Only AI chat and automated agent
work require a connected provider.
