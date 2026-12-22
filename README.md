# Wiener Netze Smart Meter — Home Assistant Integration

Home Assistant custom component that fetches energy consumption data from the Wiener Netze Smart Meter portal and inserts it as hourly statistics for the Energy Dashboard.

## Features

- Fetches 15-minute interval data from Wiener Netze, aggregates to hourly values
- Three energy roles: **Total** (V002), **Grid/Restnetzbezug** (G001), **PV/Eigendeckung** (G003)
- Feed-in meters (Einspeisezählpunkt): energy fed into the grid (E002), split into the share fed into an energy community (EEG/BEG) and the rest
- Inserts **external statistics** for the HA Energy Dashboard — no conflicts with HA's auto-recorded statistics
- Hourly statistics keyed on the UTC timestamps the API delivers — the Energy Dashboard groups them by your local day (CET/CEST) when it displays them
- Meter reading sensor showing the current counter value (kWh)
- Diagnostic sensor showing last import timestamp
- Service action `wiener_netze_smart_meter.fetch_data` with configurable `days` parameter — no automatic polling, fully controlled via HA automations
- Two auth methods: KEYCLOAK_IDENTITY cookie or username/password

## Compared with WienerNetzeSmartmeter (`wnsm`)

[WienerNetzeSmartmeter](https://github.com/DarwinsBuddy/WienerNetzeSmartmeter) is the older, widely used integration for the same portal. Both import hourly external statistics for the Energy Dashboard. They differ here (compared with wnsm v1.9.1):

| | This integration | wnsm |
|---|---|---|
| Statistics per consumption meter | Total, grid (Restnetzbezug) and PV self-consumption (Eigendeckung), separately | Total consumption |
| Login | log.wien username and password, or the `KEYCLOAK_IDENTITY` cookie when the password login fails | Username and password |
| Fetching | On demand with `fetch_data`, usually from an automation; backfills up to 3 years in one call | Automatic: polls every 6 hours, imports statistics once the newest stored hour is over 24 hours old |
| Meter setup | One entry per meter, entered by hand | Finds all active meters at login |

Choose this integration if you have a PV system or share in an energy community (Energiegemeinschaft) and want to see grid and PV parts apart, or if the password login does not work for you. Choose wnsm if you want automatic fetching with no automation to set up.

## Installation

### HACS (recommended)

The integration is in the [HACS](https://hacs.xyz/) default store.

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=slettmayer&repository=wiener-netze-smart-meter&category=integration)

1. In HACS, search for **"Wiener Netze Smart Meter"** and download it (or use the button above).
2. Restart Home Assistant.

### Manual

1. Copy the `custom_components/wiener_netze_smart_meter` folder into the `custom_components` directory of your Home Assistant instance.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings** → **Devices & Services** → **Add Integration**.
2. Search for "Wiener Netze Smart Meter".
3. **Step 1:** Choose authentication method:
   - **KEYCLOAK_IDENTITY Cookie** — visit https://smartmeter-web.wienernetze.at/, open browser developer tools, and copy the `KEYCLOAK_IDENTITY` cookie value.
   - **Username & Password** — enter your log.wien credentials (may not be supported by the Keycloak client).
4. **Step 2:** Enter your credentials and meter details:
   - **Geschaeftspartner** — your user ID (e.g., `1202381355`)
   - **Zaehlpunktnummer** — your meter number (e.g., `AT0010000000000000001000015444485`)
   - **Meter type** — **Consumption** for your normal meter, **Feed-in** for a separate feed-in meter (Einspeisezählpunkt), e.g. of a PV system. Add each meter as its own entry.

## Usage

The integration does **not** poll automatically. Use the service action to fetch data:

### Service: `wiener_netze_smart_meter.fetch_data`

| Parameter | Default | Range | Description |
|-----------|---------|-------|-------------|
| `days`    | 7       | 1–1095 | Number of days in the past to fetch data for |

### Daily automation example

```yaml
automation:
  - alias: "Fetch Smart Meter Data Daily"
    trigger:
      - platform: time
        at: "04:00:00"
    action:
      - service: wiener_netze_smart_meter.fetch_data
        data:
          days: 7
```

### Initial bulk import

Call the service once manually with a larger window to backfill historical data:

```yaml
service: wiener_netze_smart_meter.fetch_data
data:
  days: 60
```

### Entities

Both sensors belong to one **Smart Meter** device per metering point, which also shows the meter's manufacturer, model and serial number once data has been fetched.

| Entity | Type | Description |
|--------|------|-------------|
| `sensor.smart_meter_*_reading` | Energy | Meter counter value (kWh) |
| `sensor.smart_meter_*_import_status` | Diagnostic | Last import timestamp + imported hours per role |

Installs set up before the device was added keep their entity IDs (`sensor.smart_meter_reading_*`, `sensor.smart_meter_import_status_*`).

### External Statistics (Energy Dashboard)

The integration inserts external statistics visible in **Developer Tools → Statistics** and usable in the **Energy Dashboard**:

| Statistic ID | Role | Description |
|-------------|------|-------------|
| `wiener_netze_smart_meter:total_*` | V002 | Total consumption |
| `wiener_netze_smart_meter:grid_*` | G001 | Grid consumption (Restnetzbezug) |
| `wiener_netze_smart_meter:pv_*` | G003 | PV self-consumption (Eigendeckung) |
| `wiener_netze_smart_meter:feed_in_*` | E002 | Energy fed into the grid (feed-in meters only) |
| `wiener_netze_smart_meter:feed_in_community_*` | — | Energy the energy community took: `feed_in` minus `feed_in_grid` (feed-in meters in an EEG/BEG only) |
| `wiener_netze_smart_meter:feed_in_grid_*` | U001/U01T | The rest of the feed-in, which the community did not take and went to the grid (Restnetzüberschuss; feed-in meters in an EEG/BEG only) |

A consumption meter gets the `total`, `grid` and `pv` statistics; a feed-in meter gets `feed_in`. Use `feed_in` in the Energy Dashboard as **Return to grid**.

A feed-in meter that takes part in an energy community also gets `feed_in_community` and `feed_in_grid`. The integration looks up the meter's communities itself on every fetch. Both cover only the hours for which Wiener Netze already reports the feed-in and the community data; a community without any data in the fetched days, e.g. one the meter has left, is skipped. A meter that feeds more than one community gets no split yet, since it is not known how Wiener Netze reports the rest for several communities; the log says so, and an issue with an example helps. If you want the split in the Energy Dashboard, add `feed_in_community` and `feed_in_grid` as two **Return to grid** sources instead of `feed_in`, so nothing is counted twice. If the split stops, e.g. after you leave the community, switch back to `feed_in` alone, since the split statistics then stop growing while `feed_in` goes on.

To use in the Energy Dashboard: **Settings → Dashboards → Energy → Add consumption/production** and search for `wiener_netze_smart_meter`.

## Upgrading from v1.x

If upgrading from a version that used entity-linked statistics (`sensor.smart_meter_total_*`, `sensor.smart_meter_grid_*`, `sensor.smart_meter_pv_*`):

1. **Delete old statistics**: Developer Tools → Statistics → search "smart_meter" → delete old entries
2. **Remove stale entities**: The old energy sensor entities will show as "unavailable" — delete them from the entity registry
3. **Re-import**: Call `wiener_netze_smart_meter.fetch_data` service
4. **Reconfigure Energy Dashboard**: Add the new external statistics (`wiener_netze_smart_meter:total_*`, etc.)

## Notes

- Data from Wiener Netze can be delayed by 2–7 days. Fetching 7 days covers the typical delay.
- Statistics are stored per UTC hour with one continuously increasing cumulative sum — it does not reset at midnight. Each fetch continues from the sum already stored before the first hour it imports, so re-fetching overlapping days updates those hours instead of double-counting them. The Energy Dashboard computes per-day consumption from the sum and groups it by your Home Assistant time zone, so days line up with local midnight without any reset.
- The KEYCLOAK_IDENTITY cookie expires periodically. When a fetch fails to authenticate, Home Assistant shows a **Re-authenticate** prompt under Settings → Devices & services; enter a fresh cookie (or your new password) there — no need to delete and re-add the integration.
