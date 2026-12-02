# Public deployment

The application uses Vercel for the React frontend, Render for the FastAPI API,
and Supabase for email/password authentication and PostgreSQL. API routes
require a verified Supabase access token; saved products and comparison links
are scoped to the signed-in Supabase user.

## 1. Configure Supabase

1. Create a Supabase project and enable email confirmation under Authentication.
2. Copy the project URL and public anon/publishable key from the API settings.
   The anon key is intended for browser use; never put the database password,
   service-role key, or JWT signing secret in a `VITE_` variable.
3. In Database settings, copy the PostgreSQL connection URI. Use the session
   pooler URI for external hosting and change the SQLAlchemy scheme to
   `postgresql+psycopg://`; URL-encode special characters in the password.
4. Set the Supabase Site URL to the deployed Vercel URL. Add that URL to the
   Authentication redirect URL allowlist.
5. Use an asymmetric JWT signing key (ES256 or RS256) when available. For legacy
   HS256 projects, set `SUPABASE_JWT_SECRET` only in Render's secret settings.

The API creates its tables at startup. Existing products with no owner are left
unassigned and are not visible to signed-in users; do not make a shared legacy
catalog public without explicitly assigning ownership.

## 2. Deploy the API to Render

1. In Render, create a Blueprint from this repository and select `render.yaml`.
   The blueprint provisions one free web service; its filesystem is ephemeral,
   so all durable data must use the Supabase PostgreSQL database.
2. In Render's environment settings, provide `SUPABASE_URL`, `DATABASE_URL`,
   `CORS_ORIGINS`, and a randomly generated `ADMIN_API_TOKEN`. Keep
   `AUTH_REQUIRED=true`. Add shopping/model API keys only if needed.
3. After the first successful deploy, copy the service URL, for example
   `https://pricepilot-ai-api.onrender.com`.

The in-process rate limiter defaults to 120 API requests/minute and 20 search
requests/minute per client address. Keep the API on one instance unless a
shared rate-limit store is added. Render's free service may sleep when idle.

## 3. Deploy the frontend to Vercel

1. Import the GitHub repository into Vercel and set **Root Directory** to
   `frontend`.
2. Set these Vercel project environment variables for Production:
   - `VITE_API_URL`: the Render service URL
   - `VITE_SUPABASE_URL`: the Supabase project URL
   - `VITE_SUPABASE_ANON_KEY`: the Supabase public anon/publishable key
3. Deploy. Copy the final Vercel production URL and set it as Render's exact
   `CORS_ORIGINS` value. Redeploy the API after changing the value.
4. Confirm the final Vercel URL is configured as Supabase's Site URL and
   redirect URL, then enable email confirmation before allowing registration.

Only the Supabase public anon key belongs in Vercel. All database credentials,
provider API keys, admin tokens, and legacy JWT secrets belong in Render's
server-side environment settings. Never commit them to the repository.

## Local development

For local API-only development without Supabase, set `AUTH_REQUIRED=false` in
`backend/.env`; never use this setting in a public deployment. The frontend
sign-in screen also requires the three `VITE_` variables in
`frontend/.env.local`. Restart Vite after changing them.

## Operational limits

This deployment uses a single-process in-memory rate limiter, provider quotas
remain the responsibility of each provider, and there is no account-recovery
or administrative UI. Monitor Supabase, Render, Vercel, and external API usage.
