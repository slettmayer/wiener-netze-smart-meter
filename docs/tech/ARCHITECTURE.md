# Architecture

## Purpose
Documents the project structure, module boundaries, layering, and data flow of the integration.

## Responsibilities
- Defining the module layout and each module's role
- Describing dependency direction between modules
- Documenting data flow from API to HA Energy Dashboard

## Non-Responsibilities
- Technology choices and library details -- see [TECH-STACK.md](TECH-STACK.md)
- Naming and style rules -- see [CONVENTIONS.md](CONVENTIONS.md)
- Domain terminology and business concepts -- see [Domain Overview](../domain/OVERVIEW.md)

## Overview

### Project Layout

```
custom_components/wiener_netze_smart_meter/
    __init__.py        # Entry setup, teardown, service registration
    api_client.py      # External API communication and authentication
    config_flow.py     # UI-driven config entry flow (2-step) + reauth
    const.py           # All constants, URLs, role codes, config keys
    coordinator.py     # DataUpdateCoordinator: fetch, aggregate, insert stats
    sensor.py          # SensorEntity definitions backed by coordinator
    manifest.json      # HA integration metadata
    services.yaml      # Service action schema for HA UI
    strings.json       # UI strings (English, canonical)
    translations/
        de.json
        en.json
```

All modules live flat inside one integration package. No sub-packages or feature folders.

### Layering

The integration follows a strict one-way dependency chain:

```
__init__.py (entry point, service registration)
    |
    v
coordinator.py (business logic: fetch, aggregate, insert)
    |
    v
api_client.py (HTTP client: auth + data fetch)
    |
    v
const.py (constants: URLs, keys, roles)

sensor.py --> coordinator.py (read-only view over coordinator data)
config_flow.py --> api_client.py (credential validation during setup and reauth)
```

No circular imports exist. Dependency direction is strictly downward.

### Module Responsibilities

- **`__init__.py`**: Wires coordinator to config entry lifecycle (`async_setup_entry`, `async_unload_entry`). Creates a private aiohttp session per entry (own cookie jar, so accounts cannot ride each other's SSO sessions) and closes it on unload. Registers `wiener_netze_smart_meter.fetch_data` service with `SupportsResponse.OPTIONAL`. Iterates all configured coordinators on service call, aggregates errors, returns structured JSON status response.
- **`api_client.py`**: Owns all HTTP communication. Two auth flows (cookie PKCE; password via scripted Keycloak login form, then the same PKCE code exchange). Three data endpoints (bewegungsdaten, meterReading, energiegemeinschaften). Raises `AuthenticationError` and `ApiError`. Hardening: credentials are only posted to a login-form action on log.wien's origin, and only redirects matching the app's origin (scheme + host, not a string prefix) count as the app redirect. Stateless -- no internal state caching.
- **`coordinator.py`**: Extends `DataUpdateCoordinator[dict]` with `update_interval=None`. `async_fetch(days)` orchestrates: authenticate, fetch the meter type's roles sequentially (3 for consumption, 1 for feed-in, plus community feed-in for a feed-in meter in an energy community) + meter reading, aggregate 15-min to hourly, build monotonically increasing cumulative sums (continued from last persisted sum in recorder), insert external statistics, update sensor data dict. Maintains `last_run: dict | None` (start, end, success, error) and `last_successful_run: str | None` (timestamp) as secondary state. A run counts as successful only if every role fetched without error. Raises `HomeAssistantError` when nothing usable imported (hard failure or all roles failed); partial failures return but are flagged unsuccessful.
- **`sensor.py`**: Two entity classes (`SmartMeterDiagnosticSensor`, `SmartMeterReadingSensor`). Both extend `CoordinatorEntity`. Reading sensor reads from `self.coordinator.data`. Diagnostic sensor state is the last run timestamp (`last_run["start"]`, any outcome); `extra_state_attributes` expose stats counts (from `self.coordinator.data`), `last_run` status (success, error, start/end), and `last_run_success_time` (from `self.coordinator.last_successful_run`). No independent state.
- **`config_flow.py`**: Two-step `ConfigFlow` (`async_step_user` -> `async_step_credentials`). Validates credentials live on a throwaway session. Deduplicates by Zaehlpunktnummer as unique ID. `async_step_reauth` -> `async_step_reauth_confirm` asks again for the credentials of the entry's auth method (cookie, or username + password with the username prefilled), validates them, and calls `async_update_reload_and_abort` -- the entry has no update listener, so the flow owns the reload.
- **`const.py`**: Single source of truth for all string constants, URLs, role codes, config keys, defaults. No inline literals in other modules.

### Data Flow

1. HA automation calls `wiener_netze_smart_meter.fetch_data` service with `days` parameter
2. `__init__.py` iterates all coordinators (one per config entry / meter)
3. Coordinator authenticates via `api_client` (produces Bearer token)
4. Coordinator calls API sequentially for each role (V002, G001, G003 for a consumption meter; E002, then the community lookup and each community's U001/U01T for a feed-in meter) + meter reading
5. Raw 15-minute Bewegungsdaten are aggregated to hourly sums (`_aggregate_to_hourly`)
6. Last known cumulative sum is fetched from recorder; hourly values are accumulated into a monotonically increasing sum
7. Statistics inserted into HA recorder via `async_add_external_statistics`
8. Coordinator stores run metadata in `last_run` (success/error/timestamps)
9. On failure, `async_fetch` raises `HomeAssistantError`; `__init__.py` aggregates errors across coordinators and re-raises
10. Sensor entities read latest values from coordinator data dict and `last_run`
11. Service returns structured JSON status response to caller

### Multi-Meter Support

Each meter (Zaehlpunkt) gets its own config entry and coordinator instance. The service action iterates all coordinators, enabling multiple meters to be fetched in one call.

## Dependencies
- All modules depend on `const.py`
- `coordinator.py` depends on `api_client.py` and `homeassistant.components.recorder`
- `sensor.py` depends on `coordinator.py`
- `config_flow.py` depends on `api_client.py`
- `__init__.py` depends on `coordinator.py`

## Design Decisions
- Flat module structure (no sub-packages) is intentional -- the integration is small enough that a single-level layout is clearer than nested packages
- `update_interval=None` means HA's built-in polling is disabled; all fetches are explicit, preventing unnecessary API calls
- Stateless API client avoids token caching issues; a fresh token is obtained on each fetch cycle

## Known Risks
- All business logic (aggregation, cumulative sums, statistics insertion) is concentrated in `coordinator.py` -- if this grows, it should be split
- No abstraction layer between the API response format and the coordinator -- API changes require coordinator changes

## Extension Guidelines
- New data sources: Add methods to `api_client.py`, call from `coordinator.py`
- New sensor types: Add entity class to `sensor.py`, register in `async_setup_entry`
- New service actions: Register in `__init__.py`, follow existing `fetch_data` pattern
- New config options: Add to `config_flow.py` steps and `const.py` keys
