# Deploying

Three pieces run in production. Everything else (load tests, validation) runs on demand.

| Piece | Where | Settings |
|---|---|---|
| Site (`apps/web`) | Vercel, from this repository | `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_DEMO_API_URL`, `NEXT_PUBLIC_POSTHOG_KEY` (the project's public key) |
| Demo service (`services/demo-api`) | A 2 vCPU container with `artifacts/` mounted, behind HTTPS | `DGA_DATABASE_URL`, `DGA_SESSION_SECRET` (random, 32+ bytes), `DGA_ALLOWED_ORIGINS` (the site URL), `DGA_POSTHOG_API_KEY` (the same public project key), `DGA_TRUST_PROXY_HEADERS=true` behind a proxy |
| Warehouse refresh | A timer next to Postgres (`deploy/systemd/`) | `DGA_POSTHOG_PROJECT_ID`, `DGA_POSTHOG_PERSONAL_API_KEY` (query read scope only), the Postgres settings |

Postgres needs the migrations in `db/migrations` (`dbmate up`). The PostHog project should
discard client IP addresses (project settings), matching what the About page says.

## Before launching the experiment

1. `dga-demo-artifacts verify` on the service host.
2. The site's CSP allows `NEXT_PUBLIC_DEMO_API_URL`'s origin; set it before building.
3. Run the warehouse refresh once with no traffic: the report should say "no data".
4. Visit an article in a private window: cookies `dga_uid`, `dga_ft` and `dga_exp` are set,
   `experiment_exposed` reaches PostHog, and a demo run appears in `app.demo_runs`.
5. Commit the launch date to `docs/experiments/onboarding_v1.md`. From then on the decision rule
   in that file is the only stopping rule.
