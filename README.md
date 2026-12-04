# skydive-theorie
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/ultimatevirus/skydive-theorie)

Containerized e-learning website for the Dutch KNVVL A &amp; B theoretical exam.

## Overview
This website helps you prepare for the KNVVL theory exams required to obtain your skydiving license (A or B brevet). It provides:

- Practice exams with randomized questions
- Topic and subtopic filtering for focused study
- Instant feedback on answers and overall performance
- Learning resources page
- Contact form for inquiries
- Dynamic practice categories are available at `/oefenen`; the METAR/TAF exercises are under `/oefenen/meteo/METAR-TAF`

##  Important Disclaimer

**These are NOT official KNVVL practice questions!**

The questions on this site are created independently for educational purposes only. If you have questions about exam content, please contact a KNVVL-approved para-centrum for accurate and up-to-date information.

##  Features

-  **Practice exams** - Make relevant A/B practice exams
-  **Dynamic METAR/TAF questions** - Train on dynamicly generated METAR/TAF questions
-  **Immediate Results** - View your score, progress, and topic breakdown instantly after exams
-  **Theory-Focused** - Train on any topic or subtopic you wish
-  **Dark/Light Mode** - Toggle between light and dark themes with theme preference saved
-  **Responsive Design** - Works on desktop and mobile devices

##  Technology Stack

- **Backend**: Flask (Python 3.14)
- **Database**: SQLite (`data.db`)
- **Containerization**: Docker
- **Production Server**: Gunicorn
- **Frontend**: Plain HTML/CSS/JavaScript with Google Fonts

The Flask entry point remains `app.py`; question database access, access-gate
throttling, and contact delivery/rate limiting live in the focused
`question_repository.py`, `access_gate_service.py`, and `contact_service.py`
modules.

##  Installation & Setup

### Local testing with Docker Compose

The default Compose file builds the application locally and starts Flask behind Traefik. Local defaults use ports `8080` and `8443` with Traefik's development certificate. It also publishes Gunicorn directly on `APP_PORT` (default `5000`), bypassing Traefik and its rate limits; restrict access to this port with a firewall and do not use this Compose file as a public production deployment.

Windows (PowerShell):

```powershell
Copy-Item .env.example .env
$env:TRAEFIK_HOST = "skydive-theorie.localhost"
$env:TRAEFIK_HTTP_PORT = "8080"
$env:TRAEFIK_HTTPS_PORT = "8443"
docker compose up --build -d
```

Linux (bash):

```bash
cp .env.example .env
export TRAEFIK_HOST="skydive-theorie.localhost"
export TRAEFIK_HTTP_PORT="8080"
export TRAEFIK_HTTPS_PORT="8443"
docker compose up --build -d
```

On Linux, prefix the `docker` commands with `sudo` if your user is not in the `docker` group.

Open `https://skydive-theorie.localhost:8443`. Your browser may show a certificate warning because this is local TLS. View logs or stop the stack with:

```bash
docker compose logs -f
docker compose down
```

### Production deployment with Docker Compose, Portainer, and Traefik

Point DNS at the server and deploy `/home/runner/work/skydive-theorie/skydive-theorie/compose.production.yml` as the production stack. It contains only the app and static services (Gunicorn is not exposed on port `5000`). Traefik, Portainer and log rotation live in `compose.infra.yml`, which must be deployed first because it creates the `skydive-proxy` network:

```bash
docker compose -p skydive-theorie-infra -f compose.infra.yml up -d --build
```

Deploy the infra stack over SSH, not from Portainer, and rarely. Portainer is reached through Traefik, so redeploying either from Portainer would cut off its own route. `compose.infra.yml` reuses the existing `skydive-theorie-prod_letsencrypt`, `skydive-theorie-prod_traefik-logs` and `portainer_data` volumes (all declared external). It needs `TRAEFIK_HOST` and `ACME_EMAIL` in the environment or a `.env` file.

When Portainer builds from the checked-out repository on the VPS, `APP_IMAGE` is not used. The standalone production stack builds from source by default.

Create a protected `.env` containing a long random `SECRET_KEY`, the public `TRAEFIK_HOST`, `ACME_EMAIL`, and the access gate settings:

```dotenv
SECRET_KEY=replace-with-a-long-random-secret
TRAEFIK_HOST=www.theorie.example.com
TRAEFIK_APEX_HOST=theorie.example.com
ACME_EMAIL=admin@example.com
ACCESS_GATE_ENABLED=1
ACCESS_CODE=replace-with-a-long-random-access-code
KNMI_API_KEY=your-rotated-knmi-key
KNMI_NOTIFICATION_API_KEY=your-notification-service-key
KNMI_OPEN_DATA_URL=https://api.dataplatform.knmi.nl/open-data
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=mailer@example.com
SMTP_PASSWORD=replace-with-an-smtp-password
SMTP_FROM_EMAIL=mailer@example.com
CONTACT_EMAIL=owner@example.com
SMTP_USE_TLS=1
SMTP_USE_SSL=0
```

The contact form requires `SMTP_HOST` and `CONTACT_EMAIL`. SMTP authentication is
used when `SMTP_USERNAME` is set. Use `SMTP_USE_SSL=1` for an SSL connection;
otherwise the default is STARTTLS on port `587`. Sending is attempted before
the form confirms success, with a 20-second SMTP timeout; if delivery fails,
the form displays an error so the message can be retried.

`TRAEFIK_HOST` is the canonical hostname the app is served on; `TRAEFIK_APEX_HOST` is the bare domain, which Traefik redirects to `TRAEFIK_HOST`. Make sure DNS records exist for both hostnames and point at the server.

Portainer Business Edition (`portainer/portainer-ee:lts`) is part of the infra stack and is available at `https://$TRAEFIK_HOST/portainer/`. It runs with `--base-url /portainer`, and its router (priority `10000`, Docker labels) strips the prefix and connects to `https://portainer:9443`. The `portainer-insecure@file` transport in `traefik/portainer.yml` skips backend certificate verification for Portainer's self-signed certificate; it must be referenced as `@file`, not `@docker`. `traefik/portainer.yml` is baked into a locally built Traefik image (`traefik/Dockerfile`) instead of bind-mounted, so the stack also deploys from Portainer Git stacks, where host bind paths to repo files don't exist. The existing `portainer_data` volume is declared `external`, so Compose never creates or removes it.

Run `python tests/traefik_portainer_check.py` with Docker available to check routing against isolated Traefik and Portainer containers. If Google Chrome is installed, the check also verifies browser-side base-path initialization.

If you want to publish the site immediately without the gate, set `ACCESS_GATE_ENABLED=0` and leave `ACCESS_CODE` empty.

Start the production stack with:

```powershell
docker compose -f compose.production.yml stop app
docker compose -f compose.production.yml up -d --build --remove-orphans
docker compose -f compose.production.yml ps
```

The production stack also runs a separate log rotation container. It rotates Traefik logs daily and retains the latest 30 rotations in the shared `traefik-logs` volume.

If you prefer immutable image deployments instead of on-host builds, set `APP_IMAGE` and use the checked-in image override:

```powershell
docker compose -f compose.production.yml -f compose.production.image.yml stop app
docker compose -f compose.production.yml -f compose.production.image.yml pull
docker compose -f compose.production.yml -f compose.production.image.yml up -d --remove-orphans
```

Only Traefik publishes ports `80` and `443`; Gunicorn remains private to the Docker network. HTTP redirects to HTTPS, and Let's Encrypt state is stored in the named `letsencrypt` volume. Production session cookies are marked `Secure`, `HttpOnly`, and `SameSite=Lax`.

Traefik applies separate per-client-IP token buckets to the app, static assets,
and apex redirect. Defaults are 300 requests per minute with a burst of 100 for
the app and apex, and 1200 per minute with a burst of 200 for static assets.
Set `APP_RATE_LIMIT_AVERAGE` and `APP_RATE_LIMIT_BURST`,
`STATIC_RATE_LIMIT_AVERAGE` and `STATIC_RATE_LIMIT_BURST`, or
`APEX_RATE_LIMIT_AVERAGE` and `APEX_RATE_LIMIT_BURST` to positive integers to
adjust them. The burst is the maximum bucket size, not an additional fixed
per-minute allowance; tokens refill continuously. Excess requests receive HTTP
429. The local Traefik router uses the app limit as well.

The limits use the remote connection address, not `X-Forwarded-For`, and assume
visitors connect directly to Traefik. IPv6 addresses are grouped by /64. Users
sharing an IP or IPv6 subnet share a budget, so monitor 429s in Traefik's access
log and tune the limits against normal usage. Counters are in memory per Traefik
instance and reset on restart; multiple Traefik instances require shared rate
limit storage or upstream enforcement. If a CDN or proxy is added, configure
trusted proxy addresses and client-IP selection at both Traefik and the app
before relying on IP-based quotas; never trust arbitrary forwarded headers.
Keep the app's Docker network inaccessible to untrusted clients because
`ProxyFix` assumes requests come through the trusted proxy.

These limits reduce per-source HTTP abuse but cannot stop distributed attacks
or saturation of the server's network link. Use upstream DDoS protection, such
as a hosting provider or CDN, for volumetric attacks. Monitor disk usage as well
as request rates: daily log rotation does not cap growth within a day.

Run `python tests/traefik_rate_limit_check.py` to check the production router
labels against an isolated Traefik instance. The check requires Docker and the
`traefik:v3.7.18` and `python:3.15-alpine3.24` images; it creates and removes its
own temporary containers and network without modifying the running stack.

Concurrency: production runs 2 `app` replicas (2 Gunicorn workers x 6 threads each, tunable with `GUNICORN_PROCESSES`/`GUNICORN_THREADS`), sized for a 4-core host. Traefik compresses responses and routes `/static/` to a small `static` nginx container, so neither consumes Gunicorn threads. The `static` service is always built from the checked-out repository, even with `compose.production.image.yml`. Repeated wrong access-gate codes are throttled per client IP (5 per minute, tracked in the shared SQLite database so it holds across workers and replicas) instead of sleeping the request thread. The client IP comes from `X-Forwarded-For` via `ProxyFix`; in production one trusted proxy hop (Traefik) is assumed, adjustable with `TRUSTED_PROXY_COUNT`.

Exam questions are not stored in the database. `seed/questions.json` is baked
into the app image, and each app process loads it into memory at startup
(`question_repository.py`). The file is validated on load; conflicting metadata
or an invalid seed prevents the app from starting. Question IDs (`Key`) must
remain stable and must never be renumbered or reused, because practice sessions
store them. Each question includes its image and source metadata; source
metadata is also listed in the top-level `source_material` collection, including
sources not yet used by a question. Update every occurrence of shared metadata
consistently. To change questions, edit the JSON and redeploy (or restart the
local app).

`Key`, `level`, `topic`, `subtopic`, `is_active`, the image and the source are
shared by all languages. `topic` and `subtopic` are Dutch keys used for
selection; topic names are translated for display through `translations.py`.
The text a visitor sees is under `translations`, one block per language:

```json
"translations": {
  "NL": {
    "question": "Wat is de eerste 25 sprongen verplicht als je net begint met wingsuiten?",
    "true_answer": "Een RSL",
    "false_answers": ["een koepel van >170sqft", "een camera", "2 visuele hoogtemeters"]
  },
  "EN": {
    "question": "What is mandatory for your first 25 jumps when you start wingsuiting?",
    "true_answer": "An RSL",
    "false_answers": ["a canopy larger than 170 sq ft", "a camera", "2 visual altimeters"]
  }
}
```

`NL` is required and `EN` is optional; a question without `EN` is shown in
Dutch on the English site. `false_answers` is a JSON list without duplicates
and without the true answer; for B questions three are picked at random per
exam. Level A answers are `Ja`/`Nee` (or `Yes`/`No`), shown in the visitor's
language. A translation must keep the same A answer and the same number of
`false_answers` as the Dutch text. The skipped test
`test_english_translations_are_complete` reports how many questions still lack
`EN`.

The persistent `app-data` volume contains `/data/data.db`, which holds runtime
data shared by all workers and replicas: METAR and TAF caches, KNMI quota
tracking, access-gate and contact-form rate limits, system status, and the METAR
reference tables. Before Gunicorn starts, `docker-entrypoint.sh` runs
`python -m db`, which creates the database if needed and adds missing entries
from `seed/metar_reference.json`; existing reference entries are preserved.
For local Python development without Docker, run `python -m db` once before
starting the app; it initializes `data.db`, or the path specified by `DB_PATH`.

Databases created by older versions contain `questions`, `image_source` and
`source_material` tables. `python -m db` drops them (and any views on them) on
the next startup. Rolling back to an older image still works: its entrypoint
recreates those tables from its own seed.

Because each image carries its own questions, old and new app replicas can run
side by side during a deployment. The `stop app` step in the commands above is
no longer needed to protect question data. Existing practice sessions store
question IDs, so changing or deleting questions may affect exams already in
progress.

### KNMI METAR configuration

The Gunicorn master starts a background MQTT listener for `dataplatform/file/v1/metar/1.0/created`. It uses the KNMI Notification Service over TLS WebSockets on port 443, with QoS 1 and a persistent client ID per app container. METARs are refreshed only when KNMI publishes a new file notification; when the event identifies an airport, only that airport is refreshed. The listener does not perform a timer-based refresh. Failed updates are logged and can be retried when a later file notification arrives.

Configure both server-side credentials through deployment environment variables; neither key is sent to the browser. `KNMI_NOTIFICATION_API_KEY` must be an API key with access to the Notification Service:

```powershell
$env:KNMI_API_KEY = "your-rotated-knmi-key"
$env:KNMI_NOTIFICATION_API_KEY = "your-notification-service-key"
$env:KNMI_OPEN_DATA_URL = "https://api.dataplatform.knmi.nl/open-data"
docker compose up --build -d
```

The app uses the `metar` dataset, version `1.0`, and retrieves the newest XML file for the notified airport on the current UTC day. METAR data is stored in the SQLite `metar` table; same-day fetch claims prevent duplicate API calls across Gunicorn processes and replicas. The `/data/data.db` volume persists this cache across deployments. Do not commit API keys to `.env` or source files, and rotate any key included in a public request.

TAFs are refreshed for each Dutch airport at startup and every 30 minutes. Each scheduled refresh bypasses the in-memory and database caches so same-day amendments replace the stored report. METARs remain notification-driven rather than timer-polled.

KNMI Open Data requests use a descriptive User-Agent, are limited to 900 requests per rolling hour across the shared database, and retry rate-limit/server errors with exponential backoff (respecting `Retry-After`). METAR and TAF requests share this account-level quota. See KNMI's [fair use policy](https://developer.dataplatform.knmi.nl/fair-use).

### IT systems status page

The public status page is available at `/it-systemen` and is not linked in the normal site navigation. A Gunicorn master process checks SMTP, KNMI Notification Service (MQTT), and KNMI Open Data in the background and stores the latest results in the shared SQLite database, so page views do not wait for provider connections. SMTP checks the configured connection, TLS, and authentication without sending a message.

If status data cannot be read, the page shows that it is temporarily unavailable and returns HTTP 503; details are logged on the server. Status reads use a one-second SQLite busy timeout.

The MQTT status uses a received notification as evidence of activity and only probes the broker and subscription when no notification has arrived in the last two hours. The Open Data check first looks for a METAR row dated today; when one exists, it does not call the API. If no row exists, it makes a lightweight authenticated files-list request no more than once every 15 minutes, subject to the shared KNMI API quota. Missing credentials are shown as not configured, and provider error details and credentials are not exposed on the page.

### Build and run the image directly

1. Clone the repository
2. run docker build . -t skydive-theorie
3. Run docker run -p 5000:5000 skydive-theorie

### Visit the currently live build
1. visit www.skydive-theorie.nl
