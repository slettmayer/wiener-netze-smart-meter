"""DataUpdateCoordinator for Wiener Netze Smart Meter."""

import logging
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api_client import ApiError, AuthenticationError, WienerNetzeApiClient
from .const import (
    COMMUNITY_FEED_IN_ROLES,
    CONF_GESCHAEFTSPARTNER,
    CONF_METER_TYPE,
    CONF_ZAEHLPUNKTNUMMER,
    DEFAULT_FETCH_DAYS,
    DOMAIN,
    FEED_IN_ROLES,
    MANUFACTURER_PREFIXES,
    METER_TYPE_FEED_IN,
    ROLE_NAMES,
    ROLES,
    ROLLE_FEED_IN,
    STAT_FEED_IN_COMMUNITY,
    STAT_FEED_IN_GRID,
)

_LOGGER = logging.getLogger(__name__)


class SmartMeterCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator that fetches smart meter data and inserts statistics."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: WienerNetzeApiClient,
    ) -> None:
        self._client = client
        self._geschaeftspartner = entry.data[CONF_GESCHAEFTSPARTNER]
        self._zaehlpunktnummer = entry.data[CONF_ZAEHLPUNKTNUMMER]
        # Entries created before meter types existed are consumption meters.
        self._is_feed_in = entry.data.get(CONF_METER_TYPE) == METER_TYPE_FEED_IN
        self._roles = FEED_IN_ROLES if self._is_feed_in else ROLES
        self._fetch_days = DEFAULT_FETCH_DAYS
        self.last_run: dict | None = None
        self.last_successful_run: str | None = None

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,  # No automatic polling — triggered via service action
        )

    @property
    def client(self) -> WienerNetzeApiClient:
        """The API client owned by this entry."""
        return self._client

    async def async_fetch(self, days: int) -> dict:
        """Fetch data for the given number of days and return status."""
        self._fetch_days = days
        start = datetime.now(UTC)
        await self.async_refresh()
        end = datetime.now(UTC)

        # A run is successful only if the coordinator completed and every role fetched
        # without error. Per-role failures are swallowed in _async_update_data, so we
        # consult result["success"] rather than relying on last_update_success alone.
        data = self.data if isinstance(self.data, dict) else {}
        succeeded = self.last_update_success and data.get("success", False)

        error_msg = None
        if not succeeded:
            if not self.last_update_success:
                error_msg = str(self.last_exception) if self.last_exception else "Unknown error"
            else:
                failed = data.get("failed_roles", [])
                error_msg = f"Failed to fetch role(s): {', '.join(failed)}" if failed else "Fetch incomplete"

        if succeeded:
            self.last_successful_run = end.isoformat()

        self.last_run = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "success": succeeded,
            "error": error_msg,
        }

        if succeeded:
            self.async_set_updated_data(self.data)
            return self.last_run

        # Not successful. Raise (failing the service call) only when nothing usable was
        # imported: a hard coordinator failure, or every role failed. A partial failure
        # keeps the data that did import and returns, flagged unsuccessful via last_run.
        imported_anything = any(data.get("stats_count", {}).values())
        if not self.last_update_success or not imported_anything:
            self.async_update_listeners()
            raise HomeAssistantError(f"Smart meter data fetch failed: {error_msg}")

        self.async_set_updated_data(self.data)
        return self.last_run

    async def _async_update_data(self) -> dict:
        """Authenticate, fetch data, aggregate, and insert statistics."""
        try:
            access_token = await self._client.authenticate()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err

        now = datetime.now(UTC)
        von = (now - timedelta(days=self._fetch_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        bis = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")

        result: dict = {
            "last_import": now.isoformat(),
            "fetch_days": self._fetch_days,
            "meter_reading": None,
            "stats_count": {},
            "failed_roles": [],
        }

        device_registry = dr.async_get(self.hass)
        if device := async_get_device_entry(
            device_registry,
            DOMAIN,
            self._zaehlpunktnummer,
            self.config_entry.entry_id,
        ):
            try:
                if active_device := await self._client.fetch_metering_point_device(
                    access_token, self._geschaeftspartner, self._zaehlpunktnummer
                ):
                    device_id = _text(active_device.get("deviceId"))
                    device_registry.async_update_device(
                        device.id,
                        manufacturer=parse_meter_manufacturer(device_id),
                        model="Smart Meter" if active_device.get("isSmartMeter") else "Meter",
                        model_id=device_id,
                        serial_number=_text(active_device.get("equipmentNumber")),
                    )
            except ApiError as err:
                _LOGGER.warning("Failed to fetch metering point device: %s", err)

        # Fetch and insert statistics for each role
        hourly_by_role: dict[str, dict[datetime, float]] = {}
        for rolle in self._roles:
            try:
                values = await self._client.fetch_bewegungsdaten(
                    access_token,
                    self._geschaeftspartner,
                    self._zaehlpunktnummer,
                    rolle,
                    von,
                    bis,
                )
            except ApiError as err:
                _LOGGER.warning("Failed to fetch %s: %s", rolle, err)
                result["stats_count"][rolle] = 0
                result["failed_roles"].append(rolle)
                continue

            if not values:
                _LOGGER.info("No data returned for rolle=%s", rolle)
                result["stats_count"][rolle] = 0
                continue

            hourly = _aggregate_to_hourly(values)
            hourly_by_role[rolle] = hourly
            count = await self._insert_statistics(rolle, hourly)
            result["stats_count"][rolle] = count

            _LOGGER.info(
                "Inserted %d hourly statistics for %s (%s)",
                count,
                ROLE_NAMES.get(rolle, rolle),
                rolle,
            )

        # Without E002 there is no grid rest, and the community series alone would
        # move ahead of it.
        if self._is_feed_in and hourly_by_role.get(ROLLE_FEED_IN):
            await self._import_community_feed_in(access_token, von, bis, result, hourly_by_role[ROLLE_FEED_IN])

        # Fetch meter reading
        try:
            readings = await self._client.fetch_meter_reading(
                access_token,
                self._geschaeftspartner,
                self._zaehlpunktnummer,
                von,
                bis,
            )
        except ApiError as err:
            _LOGGER.warning("Failed to fetch meter reading: %s", err)
        else:
            if readings:
                result["meter_reading"] = _parse_meter_reading(readings[-1])

        # A run is successful only when every role fetched without error. Meter-reading
        # failures are tolerated and do not affect success.
        result["success"] = not result["failed_roles"]

        return result

    async def _import_community_feed_in(
        self,
        access_token: str,
        von: str,
        bis: str,
        result: dict,
        feed_in: dict[datetime, float],
    ) -> None:
        """Split the feed-in into the share energy communities took and the rest, which went to the grid."""
        try:
            participations = await self._client.fetch_energy_communities(
                access_token, self._geschaeftspartner, self._zaehlpunktnummer
            )
        except ApiError as err:
            # The lookup runs for every feed-in meter, also those in no community;
            # it must not turn their imports into failures.
            _LOGGER.warning("Failed to fetch energy communities: %s", err)
            return

        community_roles: dict[str, list[str]] = {}
        for eg_id, rolle in participations:
            if rolle in COMMUNITY_FEED_IN_ROLES:
                community_roles.setdefault(eg_id, []).append(rolle)
        if not community_roles:
            return

        surpluses: list[dict[datetime, float]] = []
        for eg_id, roles in community_roles.items():
            # A community may list both roles; only one of them carries data.
            for rolle in roles:
                try:
                    values = await self._client.fetch_bewegungsdaten(
                        access_token,
                        self._geschaeftspartner,
                        self._zaehlpunktnummer,
                        rolle,
                        von,
                        bis,
                        eg_id,
                    )
                except ApiError as err:
                    # Without every community the split would be wrong.
                    _LOGGER.warning("Failed to fetch %s for energy community %s: %s", rolle, eg_id, err)
                    result["stats_count"][STAT_FEED_IN_COMMUNITY] = 0
                    result["failed_roles"].append(rolle)
                    return
                if hourly := _aggregate_to_hourly(values):
                    surpluses.append(hourly)
                    break
            else:
                # Listed but silent for the whole window, e.g. a participation that ended.
                _LOGGER.info("Energy community %s reported no feed-in in the fetched period", eg_id)

        if not surpluses:
            return
        if len(surpluses) > 1:
            # Each community reports its own Restnetzueberschuss; how those combine for a
            # meter in several communities is unknown, and a guess would import a wrong split.
            _LOGGER.warning(
                "The feed-in split is not supported yet for a meter in %d energy communities; "
                "please report this at https://github.com/slettmayer/wiener-netze-smart-meter/issues",
                len(surpluses),
            )
            return

        # Only hours E002 and the community both report, so both statistics cover the
        # same hours.
        surplus = surpluses[0]
        covered = set(feed_in) & set(surplus)
        grid = {hour: min(surplus[hour], feed_in[hour]) for hour in covered}
        community = {hour: feed_in[hour] - grid[hour] for hour in covered}
        result["stats_count"][STAT_FEED_IN_COMMUNITY] = await self._insert_statistics(STAT_FEED_IN_COMMUNITY, community)
        result["stats_count"][STAT_FEED_IN_GRID] = await self._insert_statistics(STAT_FEED_IN_GRID, grid)

    async def _insert_statistics(self, rolle: str, hourly: dict[datetime, float]) -> int:
        """Build monotonically increasing sums and insert as external statistics."""
        if not hourly:
            return 0

        role_name = ROLE_NAMES.get(rolle, rolle)
        zpn_suffix = self._zaehlpunktnummer[-8:]
        statistic_id = f"{DOMAIN}:{role_name}_{zpn_suffix}"

        metadata = StatisticMetaData(
            has_mean=False,
            has_sum=True,
            mean_type=StatisticMeanType.NONE,
            unit_class="energy",
            name=f"Smart Meter {role_name.replace('_', ' ').title()}",
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_of_measurement="kWh",
        )

        # Find baseline cumulative sum from just before the earliest API hour.
        # This allows backfilling hours that arrive out-of-order from the API.
        earliest_hour = min(hourly)
        baseline_sum = await self._get_baseline_sum(statistic_id, earliest_hour)

        # Build statistics for ALL hours in the API response.
        # async_add_external_statistics does upsert: existing hours are updated,
        # new hours (backfilled) are inserted. No data is skipped.
        cumulative = baseline_sum
        statistics: list[StatisticData] = []
        for hour_start in sorted(hourly):
            value = hourly[hour_start]
            cumulative += value
            statistics.append(StatisticData(start=hour_start, state=value, sum=cumulative))

        if statistics:
            async_add_external_statistics(self.hass, metadata, statistics)
            _LOGGER.debug(
                "Inserted %d external statistics for %s (baseline_sum=%.3f)",
                len(statistics),
                statistic_id,
                baseline_sum,
            )

        return len(statistics)

    async def _get_baseline_sum(self, statistic_id: str, before: datetime) -> float:
        """Get the cumulative sum from the last recorded stat before a timestamp."""
        recorder = get_instance(self.hass)

        # Fast path: check the hour immediately before (common case with continuous data)
        stats = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            before - timedelta(hours=1),
            before,
            {statistic_id},
            "hour",
            None,
            {"sum"},
        )
        if stats.get(statistic_id):
            return stats[statistic_id][-1]["sum"]

        # Slow path: widen search for gaps in data
        lookback = timedelta(days=max(self._fetch_days, 30))
        stats = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            before - lookback,
            before,
            {statistic_id},
            "hour",
            None,
            {"sum"},
        )
        if stats.get(statistic_id):
            return stats[statistic_id][-1]["sum"]

        return 0.0


def _aggregate_to_hourly(values: list[dict]) -> dict[datetime, float]:
    """Aggregate 15-min interval values to hourly sums."""
    hourly: dict[datetime, float] = defaultdict(float)

    for v in values:
        wert = v.get("wert")
        zeitpunkt = v.get("zeitpunktVon")
        if wert is None or zeitpunkt is None:
            continue

        try:
            ts = datetime.fromisoformat(zeitpunkt)
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
        except ValueError:
            _LOGGER.debug("Could not parse timestamp: %s", zeitpunkt)
            continue

        kwh = _to_finite_float(wert)
        if kwh is None:
            _LOGGER.debug("Could not parse value %r at %s", wert, zeitpunkt)
            continue

        hour_start = ts.replace(minute=0, second=0, microsecond=0)
        hourly[hour_start] += kwh

    return dict(hourly)


def _parse_meter_reading(reading: dict) -> float | None:
    """Return the reading's counter value in kWh, or None when it is missing or not numeric."""
    messwert = reading.get("messwert")
    value = _to_finite_float(messwert)
    if value is None:
        _LOGGER.warning("Ignoring meter reading with unusable value: %r", messwert)
        return None

    _LOGGER.info("Latest meter reading: %s kWh", value)
    return value


def _to_finite_float(value: object) -> float | None:
    """Convert an API value to float, or None when it is missing, not numeric, NaN or infinite."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: json.loads turns an oversized integer literal into an int
        # that does not fit a float.
        return None
    # float() accepts "nan" and "inf"; neither is a usable energy value, and the
    # recorder and the TOTAL_INCREASING sensor would both take them as real data.
    return number if math.isfinite(number) else None


def _text(value: object) -> str | None:
    """Return a non-empty string from the API, or None for anything else."""
    return value if isinstance(value, str) and value else None


def async_get_device_entry(
    device_registry: dr.DeviceRegistry,
    domain: str,
    identifier: str,
    config_entry_id: str,
) -> dr.DeviceEntry | None:
    """Compatibility helper: return a device entry for one identifier and config entry across HA versions."""
    get_by_identifier = getattr(device_registry, "async_get_device_by_identifier", None)
    if callable(get_by_identifier):
        return get_by_identifier((domain, identifier), config_entry_id)

    # Deprecated variant
    return device_registry.async_get_device(identifiers={(domain, identifier)})


def parse_meter_manufacturer(meter_id: str | None) -> str | None:
    """Map Wiener Netze meter number prefix to manufacturer.

    `Source <https://www.wienernetze.at/smart-meter-bedienung>`
    """
    if not meter_id:
        return None

    normalized = meter_id.strip().upper()
    for prefix, manufacturer in MANUFACTURER_PREFIXES:
        if normalized.startswith(prefix):
            return f"{manufacturer} (Wiener Netze)"
    return "Wiener Netze"
