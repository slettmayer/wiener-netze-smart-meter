# Changelog

## 2.11.0

- Add: feed-in meters in an energy community (EEG/BEG) also import the energy the community took as `wiener_netze_smart_meter:feed_in_community_*`, and the rest that went to the grid (Restnetzüberschuss) as `wiener_netze_smart_meter:feed_in_grid_*`. The integration finds the meter's community itself; there is nothing to configure. A meter in more than one community gets no split yet ([#51](https://github.com/slettmayer/wiener-netze-smart-meter/issues/51))
- Thanks to @gerihouse for the request and the API call that showed the way!
- Fix: with several meters, the `fetch_data` response reports `success: false` when any meter imported only part of its data; it reported `true` as long as nothing failed outright. Each meter's own result in `meters` is unchanged
- Fix: a timeout while fetching one data series counts as a failed series, like a connection error, so the series that did arrive are still imported; it used to fail the whole fetch

## 2.10.0

- Add: both sensors now belong to a **Smart Meter** device per metering point, which shows the meter's manufacturer, model and serial number after the next data fetch. Existing installs keep their entity IDs; only the displayed names change, e.g. "Smart Meter Reading 12345678" becomes "Smart Meter 12345678 Reading". New installs get `sensor.smart_meter_<id>_reading` and `sensor.smart_meter_<id>_import_status`
- Change: the Import Status sensor is a timestamp sensor, so the UI shows the last run as relative time ("5 minutes ago"). Its history is kept; the state now has second instead of microsecond precision
- Thanks to @Bungeefan for the device support and the timestamp sensor ([#55](https://github.com/slettmayer/wiener-netze-smart-meter/pull/55), [#56](https://github.com/slettmayer/wiener-netze-smart-meter/pull/56))!

## 2.9.0

- Add: the `fetch_data` service accepts up to 1095 days (3 years), the full history the Wiener Netze Smart Meter portal keeps; the limit was 365 days
- Thanks to @Bungeefan for raising the limit ([#52](https://github.com/slettmayer/wiener-netze-smart-meter/pull/52))!

## 2.8.0

- Add: feed-in meters (Einspeisezählpunkt). Choose **Feed-in** as the meter type when adding the meter; the integration then imports the energy fed into the grid as the statistic `wiener_netze_smart_meter:feed_in_*`, which the Energy Dashboard can use as *Return to grid* ([#47](https://github.com/slettmayer/wiener-netze-smart-meter/issues/47))
- A feed-in meter added with an earlier version was set up as a consumption meter: delete it and add it again with the meter type **Feed-in**. Existing consumption meters need no change
- Add: should Wiener Netze report 15-minute values in Wh, they are converted to kWh. No Wh data has been reported so far, and the feed-in test confirmed kWh values, so existing statistics need no re-import

## 2.7.3

- Fix: username/password login works again. log.wien no longer allows the direct password grant for the Smart Meter client, so every password login failed with `unauthorized_client`; the integration now signs in through the log.wien login form instead
- Fix: each config entry uses its own HTTP session, so two accounts never share a log.wien login, and a wrong password can no longer pass setup or re-authentication while another login is still active
- Thanks to @Lukas0907 for tracking down the login change and contributing the fix ([#43](https://github.com/slettmayer/wiener-netze-smart-meter/pull/43))!

## 2.7.2

- Chore: the README install step leads with searching for the integration in HACS directly, keeping the custom-repository route as the fallback

## 2.7.1

- Bump dependency (Dependabot)

## 2.7.0

- Add: re-authentication. When the KEYCLOAK_IDENTITY cookie (or password) stops working, Home Assistant now shows a **Re-authenticate** prompt where you paste the new cookie or password; previously the entry stayed loaded, imports silently stopped, and the only way back was deleting and re-adding the integration
- Add: `hacs.json` declares the minimum Home Assistant version, 2025.11.0 — the statistics code has required it all along (`StatisticMeanType` needs 2025.4, `unit_class` needs 2025.11), HACS just did not know
- Fix: a missing, non-numeric, NaN or infinite meter reading no longer fails a fetch whose statistics were already imported; the meter reading sensor is left empty instead of showing 0 kWh
- Fix: a non-numeric, NaN or infinite 15-minute value is skipped instead of failing the fetch or entering the statistics
- Fix: README no longer claims cumulative sums reset at local midnight — they stopped resetting when the integration moved to monotonic sums; the README now describes how statistics are actually stored
- Add: automated tests (pytest + `pytest-homeassistant-custom-component`) run in CI

## 2.6.8

- Bump dependency (Dependabot)

## 2.6.7

- Bump dependency (Dependabot)

## 2.6.6

- Bump dependency (Dependabot)

## 2.6.5

- Bump dependency (Dependabot)

## 2.6.4

- Bump dependency (Dependabot)

## 2.6.3

- Add: releases now carry a `wiener_netze_smart_meter.zip` asset and HACS installs from it (`zip_release` in `hacs.json`), instead of fetching every file individually through the GitHub API — faster, and it makes installs countable, since GitHub reports a download count per release asset
- Nothing about the integration itself changed: same sensors, same service, no reconfiguration needed
- Downgrading to 2.6.2 or earlier still works — those releases have no archive and their tagged `hacs.json` has no `zip_release`, so HACS falls back to the file-by-file download for them

## 2.6.2

- Bump dependency (Dependabot)

## 2.6.1

- Bump dependency (Dependabot)

## 2.6.0

- Add brand icon (`brand/` folder) so the integration shows its icon in the HA UI via the Brands Proxy API (HA 2026.3+)
- Set `integration_type` to `service` in the manifest
- Document installation via HACS in the README

## 2.5.2

- Add MIT `LICENSE` file — required by HACS validation (unblocks the Validate + Auto Release pipelines)
- Bump dependency (Dependabot)

## 2.5.1

- Fix: send the now-mandatory `wandler=false` query parameter on bewegungsdaten requests — Wiener Netze began rejecting requests without it (HTTP 400 "Required parameter 'wandler' is not present")

## 2.5.0

- Fix: send `Accept: application/json` header on API requests — Wiener Netze now rejects requests without it (HTTP 400, no data imported)
- Fix: include the API response body in error messages so failures are diagnosable from the warning log
- Import status sensor: state now reflects the last run (any outcome); `last_run_success`/`last_run_error` now correctly reflect per-role fetch failures (a run counts as successful only if all roles fetch); added `last_run_success_time` attribute showing the last successful run

## 2.4.2

- Fix: backfill late-arriving API data instead of silently discarding hours older than the last recorded statistic

## 2.4.1

- Fix: import status sensor missing last_run attributes due to listener notification timing

## 2.4.0

- fetch_data service action now fails visibly on authentication and critical errors
- fetch_data returns status JSON response (start, end, success) via SupportsResponse
- Diagnostic sensor exposes last run status, error flag, and error message in attributes

## 2.3.0

- Automate releases: version change in manifest.json triggers tag + GitHub release after validation passes
- Add dependabot auto-bump: patch version and changelog entry created automatically on Dependabot PRs
- Rename CI workflow to Validate with gate job for branch protection
- Simplify changelog format: flat bullets, no Unreleased section

## 2.2.2

- Fix: use recorder's dedicated executor for DB queries

## 2.2.1

- Fix: sensors stuck on "unavailable" — run get_last_statistics in executor thread

## 2.2.0

- Statistics now use monotonically increasing sum (no daily reset) and hourly consumption as state
- stat_type: state shows hourly consumption bars, stat_type: change works without negative spikes
- Query recorder for last known sum before inserting (idempotent across restarts)

## 2.1.0

- Add CI pipeline: ruff lint/format, hassfest, HACS validation on push/PR
- Add release workflow: auto-creates GitHub release from CHANGELOG.md on tag push
- Add ruff linter/formatter configuration (pyproject.toml)
- Add HACS repository config (hacs.json)
- Add CHANGELOG.md and CONTRIBUTING.md with documented dev workflow
- Add CLAUDE.md and structured documentation (architecture, conventions, domain)
- Fix: removed URLs from translation strings (hassfest compliance)
- Fix: added issue_tracker to manifest.json (HACS compliance)

## 2.0.0

- Complete rebuild with clean architecture
- Switch to external statistics (no more HA auto-recording conflicts)
- Timezone-correct day grouping (CET/CEST)
- aiohttp instead of blocking requests
- Two auth methods: KEYCLOAK_IDENTITY cookie or username/password
- Service action fetch_data instead of automatic polling
- Removed energy sensor entities (total/grid/pv) — replaced by external statistics
