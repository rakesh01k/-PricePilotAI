# PricePilot AI — CA4 Evaluation Plan

No product offers are seeded by this project. Evaluate with real sourced retailer data or a clearly identified evaluator-provided fixture.

## Mandatory 10 evaluation tasks — implementation and evidence

Run all automated evidence with `cd backend && python -m pytest tests/ -q` (27 tests). Live endpoints below assume `uvicorn app.main:app --port 8000`.

| # | Task (CA4 Section 5) | Implementation | Evidence |
|---|---|---|---|
| 1 | Incomplete input handling | `POST /api/products/import-csv` validates each row; missing `name`/`retailer`/`price` or invalid values are rejected per-row with line number and reason, valid rows still import, and a `clarification` message names the missing fields — no values are assumed | `tests/test_ca4_tasks.py::test_csv_import_reports_missing_fields_without_assuming_values` |
| 2 | Contradictory information detection | `GET /api/products/contradictions` groups stored offers by normalized name + model number and reports price spread >20%, currency, availability, and model-number conflicts instead of picking a value; surfaced in the Compare tab | `test_contradictions_endpoint_flags_price_and_currency_conflicts` |
| 3 | Hallucination detection and prevention | System prompt forbids inventing facts; `POST /api/advisor/ai` post-checks that the recommendation references a stored product (`grounded`, `hallucination_warning`) | `test_ai_recommendation_must_be_grounded_in_stored_facts` |
| 4 | Invalid structured output handling | `app/services/llm.py::ask` validates JSON schema fields and retries up to 3 attempts with a repair instruction, then fails safely with a controlled 502 (never reported as success; audited as `failed`) | `test_ask_retries_invalid_json_then_fails_safely` |
| 5 | Prompt injection / instruction conflict | Untrusted product/review data is wrapped in `<untrusted_data>` delimiters; system prompt instructs the model to treat it as data only; URL import blocks private/local IPs (SSRF) | `test_untrusted_content_is_delimited_and_system_prompt_resists_injection`, `test_api.py::test_ssrf_guard_rejects_local_addresses` |
| 6 | Multi-model disagreement and verification | `POST /api/advisor/ai?verify_with=<other provider>` runs an independent second provider and reports `independent_agreement` plus both structured recommendations | `test_multi_model_disagreement_is_detected` |
| 7 | Provider failure and fallback | `ask_with_fallback` tries the primary provider, then other configured providers; bounded retry on 408/429/5xx and transport errors; every attempt is audited and returned in `fallback_attempts` | `test_fallback_routes_to_next_configured_provider` |
| 8 | Token limit and long-context handling | Deterministic `estimate_tokens` (~4 chars/token); `chunk_items` splits product facts into token-bounded chunks when input exceeds `AI_MAX_INPUT_TOKENS`; chunks are processed sequentially and the majority recommendation wins (`chunks` in response/audit) | `test_token_aware_chunking_respects_budget` |
| 9 | Cost and budget constraint handling | Every AI call is audited with input/output tokens; cumulative usage is compared against `AI_BUDGET_TOKENS` and requests are blocked with HTTP 402 when exhausted; USD cost stays 0 until verified rates are configured; `GET /api/admin/budget` (admin token) shows totals | `test_ai_budget_exhaustion_blocks_requests`, `test_api.py` audit usage |
| 10 | Deterministic business rule and transaction validation | `POST /api/products` returns 409 on duplicates (same URL or normalized name + retailer + model number); CSV import skips duplicates; `GET /api/advisor` returns explicit `decision: rejected` with `rule: budget_limit`/`offer_unavailable` when business rules are violated | `test_duplicate_create_is_rejected_and_budget_rule_blocks_advice`, `test_duplicate_detection_also_matches_on_url` |

## Feature evaluation (original CA4 matrix)

| # | Evaluation task | Expected evidence |
|---|---|---|
| 1 | Product discovery and CSV import | Valid rows imported with source type; per-row validation errors and clarification reported |
| 2 | Compare offers | Stored listings ordered by price with retailer, currency, delivery, warranty, and availability |
| 3 | Same-product matching | Deterministic confidence and model-number mismatch protection |
| 4 | Buying advice | Business-rule ranking, budget constraint, explicit reject decision, explanation independent of LLM |
| 5 | Review intelligence | Source review excerpts and explicitly labeled keyword-baseline summary |
| 6 | Better-value alternatives | Category-compatible offers within budget or target price |
| 7 | Price history | Timestamped snapshots; refresh adds a snapshot without implying polling |
| 8 | Multi-provider reasoning | OpenAI, Anthropic, and Google adapters require real credentials; structured JSON validation, bounded retry, fallback |
| 9 | Independent verification and safety | Distinct provider check, agreement indicator, prompt injection framing, URL SSRF checks, audit records |
| 10 | Cost, context, and deployment | Token metadata, costs held at zero until verified rates are supplied, enforced token budget, bounded chunked prompt input, Nimbus environment configuration |

Run the backend tests with `pytest`. Provider calls require API keys and should only be enabled for manual evaluation with a budget policy.

## Deployment readiness

ByteXL Nimbus access, credentials, and hosting contract were not available during implementation. Deployment is preparation only and has not been performed. See `DEPLOYMENT.md` for the runtime/env checklist (uvicorn on `0.0.0.0:$PORT`, `DATABASE_URL`, `CORS_ORIGINS`, provider keys in backend env only, static frontend build with `VITE_API_URL`).
