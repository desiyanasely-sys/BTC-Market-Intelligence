# BIT AI Agent (Railway)

Standalone, read-only chat backend for the BTC Intelligence website. This service is deliberately separate from the Binance Relay.

## Railway setup

Create a **new Railway service** from this same repository. Do not change the existing Binance Relay service.

- Root Directory: `/agent-service`
- Start Command: `npm start` (or let Railway use the package script)
- Runtime: Node.js 20+

Set these Railway Variables (never commit their values):
- `OPENAI_API_KEY`: your OpenAI API key
- `AGENT_API_TOKEN`: a long, random access token used by the BIT page
- `OPENAI_MODEL`: optional; defaults to `gpt-6.3-astra`

After deployment, the service exposes:
- `GET /health` — requires `Authorization: Bearer <AGENT_API_TOKEN>`
- `POST /chat` — requires the same bearer token; JSON body: `{ "message": "...", "history": [] }`

## Safety

This initial version has no GitHub, Cloudflare, Railway, Binance, Telegram, shell, filesystem, or trading tools. It cannot change code or execute trades. It only sends chat input to the OpenAI Responses API. The OpenAI API key remains on Railway and is never sent to the browser.

The web page asks for the Railway service URL and Agent access token. The access token stays in page memory for the current tab; only the service URL is retained in session storage. Use HTTPS.

## Deploy

Railway deploys this folder as its own service. Keep the existing Binance Relay root directory and environment variables unchanged.
