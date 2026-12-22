# Wiener Netze Smart Meter
> Home Assistant custom component that fetches energy consumption data from the Wiener Netze Smart Meter portal and inserts it as hourly statistics for the Energy Dashboard.

## Quick Reference
- **Install**: Copy `custom_components/wiener_netze_smart_meter/` into HA's `custom_components/` directory, restart HA
- **Test**: `pip install -r requirements_test.txt && python -m pytest` (Python 3.14 per `.python-version`; `pytest-homeassistant-custom-component` pins the HA core version)
- **Lint**: `pip install -r requirements_lint.txt && ruff check . && ruff format . --check` (config in `pyproject.toml`; the ruff version is pinned so local and CI agree)

## Architecture Overview
Standard Home Assistant custom component with flat module layout under `custom_components/wiener_netze_smart_meter/`. Strict one-way dependency chain:

- `__init__.py` -- entry point, service registration (with `SupportsResponse.OPTIONAL`), lifecycle
- `coordinator.py` -- DataUpdateCoordinator: fetch orchestration, aggregation, statistics insertion, error propagation via `HomeAssistantError`
- `api_client.py` -- HTTP client: auth (cookie PKCE + scripted login-form password auth) and API calls
- `sensor.py` -- read-only CoordinatorEntity sensors (diagnostic + meter reading)
- `config_flow.py` -- two-step UI config flow with live credential validation, plus a reauth flow for expired credentials
- `const.py` -- all constants, URLs, role codes, config keys (single source of truth)

Data flow: HA automation triggers `fetch_data` service -> coordinator authenticates -> fetches its roles sequentially (3 for a consumption meter, 1 for a feed-in meter plus its energy-community feed-in) + meter reading -> aggregates 15-min to hourly -> builds monotonically increasing sums -> inserts external statistics into HA recorder -> returns structured JSON status response.

## Tech Stack
- Python 3.13+ at runtime (the Home Assistant 2025.11.0 floor in `hacs.json`); ruff targets `py312`; tests run on 3.14 (`.python-version`)
- aiohttp for async HTTP (HA-provided)
- voluptuous for schema validation (HA-provided)
- HA Recorder for external statistics (`async_add_external_statistics`)
- Consumes Wiener Netze Smart Meter REST API and log.wien Keycloak OIDC

## Core Conventions
- All constants in `const.py` with `UPPER_SNAKE_CASE` and prefixes (`CONF_`, `SERVICE_`, `ROLLE_`)
- Public async methods use `async_` prefix; private methods use `_` prefix
- Double quotes for strings; `%`-style formatting for `_LOGGER` calls
- Full type annotations with `X | Y` union syntax
- One-line docstrings on every module, class, and method
- Custom exceptions: `AuthenticationError`, `ApiError` in `api_client.py` with `raise ... from err` chaining
- See [CONVENTIONS.md](docs/tech/CONVENTIONS.md) for full detail

## Business Domain
Austrian smart meter energy integration. Fetches 15-minute Bewegungsdaten (consumption records) from Wiener Netze for three energy roles -- Total (V002), Grid/Restnetzbezug (G001), PV/Eigendeckung (G003) -- or, for a feed-in meter (meter type chosen per entry), Einspeisung (E002), split into the share an energy community took and the rest to the grid (Restnetzüberschuss U001/U01T, discovered per `egId`) -- aggregates to hourly statistics with monotonically increasing cumulative sums for the HA Energy Dashboard. See [Domain Overview](docs/domain/OVERVIEW.md) for terminology and entity details.

## CI/CD
- **Validate**: ruff lint+format, pytest, hassfest, HACS validation, release-archive build + gate job on every push to `main` and PR (`.github/workflows/validate.yml`)
- **Release**: auto-creates tag + GitHub release after validate succeeds on main when version changes (`.github/workflows/release.yml`), then deletes that version's test builds; the release carries a `wiener_netze_smart_meter.zip` asset that only `scripts/build_release_zip.sh` builds — its files must sit at the **archive root** and the asset name must match `filename` in `hacs.json` exactly, or HACS installs break; the script checks both -- see [TECH-STACK.md](docs/tech/TECH-STACK.md#the-release-archive----zip_release)
- **Pre-release**: `gh workflow run prerelease.yml --ref <branch>` publishes a test build `v<version>b<n>` from a feature branch for users to install via the HACS pre-release switch; needs an unreleased version in `manifest.json` (`.github/workflows/prerelease.yml`)
- **Dependabot**: monitors GitHub Actions versions and the Python pins in `requirements_lint.txt` and `requirements_test.txt`; a Dependabot merge gets no version bump and produces no release, since nothing it updates ships; Dependabot PRs auto-merge once `gate` passes (`.github/workflows/dependabot-auto-merge.yml`)
- **Dev workflow**: see [CONTRIBUTING.md](CONTRIBUTING.md) -- branch, lint, bump version + changelog in PR, merge triggers release
- **HACS**: `hacs.json` present; listed in the HACS default store since 2026-10-18 ([hacs/default#9257](https://github.com/hacs/default/pull/9257)); installable via HACS, which downloads the release archive (`zip_release`)

## Structural Risks
- Tests patch the API client, so nothing exercises the real Wiener Netze / log.wien HTTP contract
- Hand-rolled PKCE implementation with static `state`/`nonce` values (non-compliant CSRF/replay protection)
- KEYCLOAK_IDENTITY cookie expires periodically; users re-enter it through the reauth flow
- All business logic concentrated in `coordinator.py`

## Detailed Guides
- [Technical Context](docs/tech/README.md) -- architecture, tech stack, conventions
- [Domain Context](docs/domain/README.md) -- business domain, entities, terminology
- [Documentation Guide](docs/README.md) -- how to maintain these docs
