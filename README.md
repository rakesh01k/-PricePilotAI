# PricePilot AI

CA4 price comparison and shopping decision application. The project does not seed fictional retailer offers. Product listings must come from user-entered facts or a sourced CSV import. URL import validates public HTTP(S) addresses but does not scrape retailers; a compliant, authorized retailer connector is still needed for automatic discovery.

## Capabilities implemented

- React comparison workspace with search, budget filtering, CSV import, offer details, price history, review signals, deterministic value ranking, and optional AI advisor.
- FastAPI API with product metadata, price snapshots, deterministic matching, alternatives, review summary, and provider readiness.
- Supabase email/password sign-in with API-side access-token verification and per-account saved-product ownership.
- Optional provider adapters for OpenAI, Anthropic, and Google; JSON validation, bounded retry, token logging, and independent second-provider check.
- URL safety checks for private/local IP targets and prompt injection framing for review/product data.
- CA4 evaluation matrix and ByteXL Nimbus preparation notes.

## Run locally

Backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Frontend, in another terminal:

```bash
cd frontend
npm install
npm run dev
```

For local API-only development, set `AUTH_REQUIRED=false` in `backend/.env`. To use the signed-in frontend, copy `frontend/.env.example` to `frontend/.env.local`, configure the Supabase project URL and public anon key, and leave backend auth enabled. Open the Vite URL printed in the terminal. API documentation is at `http://127.0.0.1:8000/docs`.

## Real data and AI setup

Import a CSV with required columns `name,retailer,price`. Optional columns include `url,category,brand,model_number,currency,availability,delivery_days,warranty,specifications,review_text`. Use `.env.example` to configure real credentials; do not commit secrets. Provider calls are disabled unless credentials are present. No provider prices are invented: cost totals stay zero until verified rates are implemented.

### Configure model APIs

Copy `backend/.env.example` to `backend/.env`, add at least one key from the provider's official console, and restart the backend. Supported adapters are OpenAI Chat Completions, Anthropic Messages, and Google Gemini `generateContent`. The provider selector reports whether a key is configured. Never paste API keys into chat or commit the `.env` file.

### Configure an open-weight model with Ollama

Install Ollama and pull a model, for example:

```bash
ollama pull llama3.2:3b
```

Set `OLLAMA_ENABLED=true`, optionally set `OLLAMA_BASE_URL=http://127.0.0.1:11434`, and set
`OLLAMA_MODEL=llama3.2:3b` in `backend/.env`. Restart the backend, then select `ollama`
from the AI advisor provider list. Ollama runs locally and can operate without provider API
credentials.

### Cost control cache

Validated AI advisor responses are cached by provider, verification provider, fallback
setting, normalized query, and supplied product facts. The cache is stored in the configured
database and expires after `AI_CACHE_TTL_SECONDS` (default: 3600 seconds). Set
`AI_CACHE_ENABLED=false` to disable reuse.

### Prompt and model-selection policy

The advisor uses the versioned `shopping-advisor/v2` prompt registry, with a system role,
few-shot examples, trusted/untrusted separation, temperature `0.1`, and top-p `0.9`.
The provider menu can use explicit provider selection or `auto` mode. Auto mode prefers
Ollama for routine low-context tasks when enabled, uses hosted providers for larger or
high-product-count tasks, and otherwise returns a controlled provider failure. The selected
provider, selection reason, and prompt version are returned by the API and written to audit
records.

### Configure live shopping search

Add `SERPER_API_KEY` to `backend/.env` to enable live shopping listings through Serper.dev. A single search can return offers from many retailers, such as Amazon.in, Flipkart, Croma, Reliance Digital, Vijay Sales, and Tata Cliq, depending on product availability. Optionally add `SERPAPI_API_KEY` for Amazon.in and Flipkart searches plus Google Web research snippets, and `EBAY_CLIENT_ID` plus `EBAY_CLIENT_SECRET` for eBay Browse results.

For AI-powered web research, configure `GOOGLE_API_KEY` or `GEMINI_API_KEY` for Gemini Web Search and/or `OPENAI_API_KEY` for OpenAI Web Search. These model APIs return cited product pages; Gemini URL searches also use URL Context to inspect the submitted public product page. Cited pages are shown without a price. Only shopping-provider offers supply comparison prices, so AI-generated prices are never treated as retailer quotes. Set `GEMINI_SEARCH_MODEL` or `OPENAI_SEARCH_MODEL` if your API account uses a different supported search model. Native AI web-search tools may have separate usage charges and quotas.

When configured, Gemini can also assess live offer relevance without receiving retailer URLs. Its assessment is diagnostic only: offers that pass the shopping provider's product matching are kept so the AI cannot hide valid retailer listings. Retailer destinations remain attached to their original offers. Prices and stock should be verified at the retailer.

The frontend shows these live search sources as selectable options. Configured sources are selected by default; searches and AI comparisons use only the selected sources. Unconfigured sources are shown but disabled. If no source is selected, the app shows saved offers without making live search requests. The Google Web (SerpApi) source supplies search-result snippets to the selected AI model for grounded product details; returned details link back to their source pages. Search-result URLs are kept out of the comparison-model prompt. For URL searches, the submitted product page is sent to Gemini URL Context after common ad-tracking parameters are removed.

## Deployment

Vercel + Render + Supabase setup instructions and deployment configuration are in [DEPLOYMENT.md](./DEPLOYMENT.md). Use production Supabase/PostgreSQL and keep `AUTH_REQUIRED=true` for public hosting.

This is an academic project, not a production shopping service. Automatic retailer discovery needs an authorized retailer/API connector. The AI budget and provider quotas require ongoing monitoring, and multi-model verification compares recommendations without claiming factual truth. See `evaluation/CA4_EVALUATION.md`.
