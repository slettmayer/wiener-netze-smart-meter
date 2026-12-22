# Domain Overview

## Purpose
Documents the business domain, core entities, terminology, external integrations, and data flow of the Wiener Netze Smart Meter integration.

## Responsibilities
- Defining domain concepts and their relationships
- Documenting the glossary of Austrian energy metering terms
- Describing feature boundaries and external integration points

## Non-Responsibilities
- Technical implementation details -- see [Architecture](../tech/ARCHITECTURE.md)
- API endpoints and auth flows -- see [Tech Stack](../tech/TECH-STACK.md)

## Overview

### Domain Classification
Smart home / energy management integration. Bridges the Wiener Netze utility portal to Home Assistant's Energy Dashboard, making Austrian smart meter consumption data visible and usable for energy tracking and automations.

### Core Entities

**Zaehlpunkt (Meter Point)** -- The physical electricity meter, identified by a Zaehlpunktnummer (33-character AT-prefix string, e.g. `AT0010000000000000001000015444485`). Primary keying entity for all data. One config entry per Zaehlpunkt.

**Geschaeftspartner (Business Partner)** -- Customer account identifier at Wiener Netze (numeric string, e.g. `1202381355`). Scopes all API calls to a specific customer.

**Bewegungsdaten (Movement Data)** -- Raw 15-minute interval energy measurement records. Each record carries a `zeitpunktVon` (ISO timestamp) and a `wert` (float, kWh).

**Rolle (Energy Role)** -- Code distinguishing the type of energy flow in a measurement series:
- `V002` -- Gesamtverbrauch (total consumption)
- `G001` -- Restnetzbezug (grid draw)
- `G003` -- Eigendeckung (PV self-coverage)
- `E002` -- Einspeisung (feed-in to the grid), only for feed-in meters
- `U001` / `U01T` -- Restnetzüberschuss (the feed-in the energy community did not take, which went to the grid), only for feed-in meters in a community; requested per community with its `egId`. The portal labels `U01T` "Restnetzüberschuss" and the chart series "Restüberschuss"; it mirrors `G001` Restnetzbezug on the consumption side

**Meter type** -- Chosen per config entry (`meter_type`). A `consumption` meter fetches `V002`, `G001` and `G003`; a `feed_in` meter (Einspeisezählpunkt, e.g. of a PV system) fetches `E002`, plus its community feed-in when it takes part in an energy community. Entries created before 2.8.0 have no `meter_type` and are consumption meters.

**Energiegemeinschaft (Energy Community)** -- An EEG (Erneuerbare-Energie-Gemeinschaft) or BEG (Bürgerenergiegemeinschaft), identified by an `egId` (e.g. `AT00100000000RC100000000000000001`). A meter can take part in several. `GET /user/zaehlpunkte/{geschaeftspartner}/{zaehlpunktnummer}/energiegemeinschaften` lists them as `[{egId, egName, participations: [{profiles: [{profileRole}]}]}]`; a 404 means none. For a feed-in meter the integration fetches the listed `U001`/`U01T` role of each community with `egId` (when both are listed, the first that returns data), and skips a community without any data in the fetched period. With one community left, it imports the Restnetzüberschuss, capped at `E002`, as `feed_in_grid`, and `E002` minus it as `feed_in_community`. Both cover the same hours: those `E002` and the community report. With more than one community left, it imports no split and logs a warning, since how their Restnetzüberschuss values combine is not known.

**Zaehlwerk/Messwert (Meter Reading)** -- Cumulative counter value on the physical meter. Monotonically increasing float in kWh.

**Hourly Statistics** -- Aggregated output unit. 15-minute Bewegungsdaten summed into hourly buckets, accumulated into monotonically increasing cumulative sums (continued from last persisted sum in recorder), inserted as HA external statistics.

**External Statistic** -- HA recorder concept for data from outside HA's sensor history. Identified by `wiener_netze_smart_meter:{role_name}_{zpn_suffix}` (e.g. `wiener_netze_smart_meter:total_15444485`).

### Terminology Glossary

| Term | Translation | Meaning |
|------|-------------|---------|
| Bewegungsdaten | Movement data | 15-minute interval metering records |
| Zaehlpunktnummer (ZPN) | Meter point number | Austrian energy market identifier for a physical metering point |
| Geschaeftspartner | Business partner | Customer/account ID in the Wiener Netze system |
| Rolle | Role | Data role code (V002/G001/G003) for energy flow type |
| Restnetzbezug (G001) | Grid consumption | Electricity drawn from the public grid |
| Eigendeckung (G003) | PV self-coverage | Electricity from rooftop PV consumed on-site |
| Einspeisung (E002) | Feed-in | Electricity fed into the grid, measured on a separate feed-in meter |
| Einspeisezählpunkt | Feed-in meter point | Meter point that measures feed-in; added as its own entry with meter type feed-in |
| Restnetzüberschuss (U001/U01T) | Remaining grid surplus | Feed-in the energy community did not take, which went to the grid |
| Energiegemeinschaft (EEG/BEG) | Energy community | Group of meters sharing locally generated energy; identified by an `egId` |
| Gesamtverbrauch (V002) | Total consumption | Total electricity consumption regardless of source |
| Messwert | Measurement value | Individual measurement -- counter reading or interval delta |
| KEYCLOAK_IDENTITY | -- | Session cookie from log.wien Keycloak realm |

### Feature Boundaries

- **Authentication**: Owns both auth paths (cookie PKCE, scripted login form + PKCE). Produces Bearer token. Depends on: Keycloak endpoints at log.wien.
- **API Data Fetching**: Owns HTTP calls to Wiener Netze API endpoints. Parses JSON to Python dicts. Depends on: access token, aiohttp session.
- **Data Aggregation & Statistics**: Owns transformation pipeline: raw 15-min records -> UTC hourly sums -> monotonically increasing cumulative sums -> HA external statistics. Depends on: api_client, HA recorder. Local-day grouping is left to the Energy Dashboard.
- **Sensor Entities**: Read-only views over coordinator data. Two sensors per meter: diagnostic (last run timestamp as state + status attributes: success, error, start/end, and `last_run_success_time` for the last successful run) and meter reading (cumulative kWh).
- **Service Action**: Owns `fetch_data` service with `SupportsResponse.OPTIONAL`. Iterates all coordinators, aggregates errors, returns structured JSON status (`success`, `start`, `end`, optional `error`); with several meters `{meters: [...], success}`, where `success` is true only when every meter succeeded. Raises `HomeAssistantError` on failure. Triggered by HA automations.
- **Configuration Flow**: Two-step UI flow with live credential validation. Deduplicates by Zaehlpunktnummer. A reauth flow re-asks only for the credentials of the entry's auth method when authentication fails.

### External Integrations

- **Wiener Netze Smart Meter API** (`service.wienernetze.at/sm/api`) -- Primary data source for consumption data and meter readings
- **log.wien Keycloak** (`log.wien/auth/realms/logwien`) -- Authentication authority issuing Bearer tokens
- **Home Assistant Recorder** -- Receives external statistics for the Energy Dashboard

### Data Timing
- Wiener Netze data can be delayed 2-7 days from the actual consumption date
- Fetching 7 days covers the typical delay window
- Cumulative sums are monotonically increasing (never reset); the recorder tracks the last known sum and new hours continue from that point

## Dependencies
- Austrian smart metering data format conventions (Energiewirtschaft)
- Wiener Netze API availability and response format
- log.wien Keycloak session management

## Design Decisions
- Monotonically increasing cumulative sums continued from the last persisted sum in the recorder. Rationale: daily-resetting sums caused negative spikes with `stat_type: change`; monotonic sums work correctly with HA Energy Dashboard's diff-based consumption calculation.
- Three sequential API calls per fetch for a consumption meter (one per role), one for a feed-in meter, plus a community lookup and one call per community it takes part in. Roles are independent data streams from the same endpoint.
- Communities and their feed-in role are discovered, not configured. Rationale: the portal web app does the same (it reads the participations from the `energiegemeinschaften` endpoint and passes each `egId` to `bewegungsdaten`), and it spares the user from looking up the `egId`. A failed lookup, including a response with a participation it cannot read, is only logged, so feed-in meters outside a community never fail on it; the community import is skipped when `E002` failed or returned no data, so the community series never moves ahead of the grid rest; a failed community fetch fails the run and imports neither community statistic, since the split would be wrong without it.
- There is no role for the community share, so `feed_in_community` is derived as `E002` minus the Restnetzüberschuss.
- The meter type is chosen by the user, not detected. Rationale: detecting it needs a meter-list call on a different API (the `api.wstw.at` gateway) that this integration does not use. Role `E002` and the `descriptor.einheit` unit handling follow another integration (DarwinsBuddy/WienerNetzeSmartmeter) that calls the same `bewegungsdaten` endpoint; values in `WH` are converted to kWh.
- KEYCLOAK_IDENTITY cookie as primary auth. Rationale: simpler than password flow.
- Password auth scripts the Keycloak login form (authorization code + PKCE) instead of the resource owner password grant. Rationale: log.wien has Direct Access Grants disabled for the `wn-smartmeter` client, so the grant always fails with `unauthorized_client`. The login is identity-first (two-step): the username POST returns a password page with a fresh form action URL, and the theme is JS-rendered (Alpine.js), so the action URL is extracted from the page script, not a `<form>` tag.
- Every config entry gets its own aiohttp session (and thus its own cookie jar), created in `async_setup_entry` and closed in `async_unload_entry`; the config and reauth flows validate on a throwaway session. Rationale: a session carries one cookie jar, and HA's shared client session would let one account's SSO session at log.wien leak into another account's login (and make credential validation accept anything while a session is active). The private jar also lets password-auth fetches reuse their own SSO session between runs instead of re-walking the login forms.

## Known Risks
- KEYCLOAK_IDENTITY cookie expires periodically; the coordinator raises `ConfigEntryAuthFailed`, which starts the reauth flow (`async_step_reauth_confirm`) so the user can paste a fresh cookie without re-adding the entry
- Wiener Netze API format changes could break parsing without warning
- No documented SLA or rate limits for the Wiener Netze API

## Extension Guidelines
- New energy roles: Add role code to `const.py`, add to the fetch loop in `coordinator.py`
- New data types from Wiener Netze: Add endpoint to `api_client.py`, processing to `coordinator.py`
- Additional sensor types: Add entity class to `sensor.py` reading from coordinator data
