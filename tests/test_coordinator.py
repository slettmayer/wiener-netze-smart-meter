"""Fetching, aggregation and statistics import."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.wiener_netze_smart_meter.api_client import ApiError, AuthenticationError
from custom_components.wiener_netze_smart_meter.const import (
    CONF_METER_TYPE,
    CONF_ZAEHLPUNKTNUMMER,
    DOMAIN,
    METER_TYPE_FEED_IN,
    ROLES,
    ROLLE_FEED_IN,
    SERVICE_FETCH_DATA,
)
from custom_components.wiener_netze_smart_meter.coordinator import (
    _aggregate_to_hourly,
    _parse_meter_reading,
    parse_meter_manufacturer,
)

from .conftest import COOKIE_DATA, ZAEHLPUNKTNUMMER, make_entry

TOTAL_STATISTIC_ID = f"{DOMAIN}:total_12345678"
FEED_IN_STATISTIC_ID = f"{DOMAIN}:feed_in_12345678"
COMMUNITY_STATISTIC_ID = f"{DOMAIN}:feed_in_community_12345678"
GRID_STATISTIC_ID = f"{DOMAIN}:feed_in_grid_12345678"
FEED_IN_DATA = {**COOKIE_DATA, CONF_METER_TYPE: METER_TYPE_FEED_IN}

# Local midnight in Vienna during summer time is 22:00 UTC, which is exactly how
# the API reports it: `"zeitpunktVon": "2026-09-19T22:00:00Z"`.
LOCAL_MIDNIGHT = datetime(2026, 9, 19, 22, tzinfo=UTC)

METER_DEVICE = {"deviceId": "LGZ0000000000001", "equipmentNumber": "000000001", "isSmartMeter": True}


def _quarter_hours(start: datetime, count: int, wert: object = 0.25) -> list[dict]:
    """Build 15-minute Bewegungsdaten records as the API returns them."""
    return [
        {
            "wert": wert,
            "zeitpunktVon": (start + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "zeitpunktBis": (start + timedelta(minutes=15 * (i + 1))).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "geschaetzt": False,
        }
        for i in range(count)
    ]


def _fake_client(values: list[dict], readings: list[dict] | None = None, auth_error: Exception | None = None):
    client = AsyncMock()
    client.authenticate.return_value = "token"
    client.authenticate.side_effect = auth_error
    client.fetch_metering_point_device.return_value = METER_DEVICE
    client.fetch_bewegungsdaten.return_value = values
    client.fetch_meter_reading.return_value = readings if readings is not None else [{"messwert": 12345.678}]
    client.fetch_energy_communities.return_value = []
    return client


async def _setup(hass, client, data: dict = COOKIE_DATA):
    entry = make_entry(data)
    entry.add_to_hass(hass)
    with patch("custom_components.wiener_netze_smart_meter.WienerNetzeApiClient", return_value=client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def _fetch(hass, days: int = 7):
    return await hass.services.async_call(
        DOMAIN, SERVICE_FETCH_DATA, {"days": days}, blocking=True, return_response=True
    )


async def _total_statistics(hass, statistic_id: str = TOTAL_STATISTIC_ID) -> list[dict]:
    await async_wait_recording_done(hass)
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        LOCAL_MIDNIGHT - timedelta(days=1),
        LOCAL_MIDNIGHT + timedelta(days=1),
        {statistic_id},
        "hour",
        None,
        {"state", "sum"},
    )
    return stats.get(statistic_id, [])


def test_quarter_hours_are_summed_into_utc_hours():
    hourly = _aggregate_to_hourly(_quarter_hours(LOCAL_MIDNIGHT - timedelta(hours=1), 8))

    assert hourly == {LOCAL_MIDNIGHT - timedelta(hours=1): 1.0, LOCAL_MIDNIGHT: 1.0}


def test_timestamps_with_an_offset_land_in_the_same_utc_hour():
    hourly = _aggregate_to_hourly([{"wert": 1.5, "zeitpunktVon": "2026-09-20T00:00:00+02:00"}])

    assert hourly == {LOCAL_MIDNIGHT: 1.5}


@pytest.mark.parametrize("wert", ["n/a", "", [], {}, "nan", "inf", "-inf", float("nan"), 10**400])
def test_a_non_numeric_value_is_skipped_not_raised(wert):
    values = _quarter_hours(LOCAL_MIDNIGHT, 4)
    values[1]["wert"] = wert

    assert _aggregate_to_hourly(values) == {LOCAL_MIDNIGHT: 0.75}


def test_records_without_value_or_timestamp_are_skipped():
    values = [{"wert": None, "zeitpunktVon": "2026-09-19T22:00:00Z"}, {"wert": 1.0}, {"wert": 1.0, "zeitpunktVon": "x"}]

    assert _aggregate_to_hourly(values) == {}


@pytest.mark.parametrize(("reading", "expected"), [({"messwert": 12.5}, 12.5), ({"messwert": "12.5"}, 12.5)])
def test_meter_reading_is_parsed(reading, expected):
    assert _parse_meter_reading(reading) == expected


@pytest.mark.parametrize("messwert", ["missing", None, "n/a", "nan", float("inf"), 10**400], ids=lambda v: repr(v)[:20])
def test_an_unusable_meter_reading_is_none_not_zero(messwert):
    """A missing counter value must not show up as a meter reading of 0 kWh."""
    reading = {} if messwert == "missing" else {"messwert": messwert}
    assert _parse_meter_reading(reading) is None


async def test_fetch_imports_hourly_statistics(hass):
    await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 8)))

    response = await _fetch(hass)

    assert response["success"] is True
    stats = await _total_statistics(hass)
    assert [s["state"] for s in stats] == [1.0, 1.0]


def _meter_device(hass, entry) -> dr.DeviceEntry | None:
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, ZAEHLPUNKTNUMMER), entry.entry_id)


async def test_fetch_fills_in_the_meter_device(hass):
    entry = await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4)))

    await _fetch(hass)

    device = _meter_device(hass, entry)
    assert device.name == "Smart Meter 12345678"
    assert device.manufacturer == "Landis+Gyr (Wiener Netze)"
    assert device.model == "Smart Meter"
    assert device.model_id == "LGZ0000000000001"
    assert device.serial_number == "000000001"


@pytest.mark.parametrize(
    "device_lookup",
    [
        {"side_effect": ApiError("boom")},
        {"return_value": None},
        {"return_value": {"deviceId": 1, "equipmentNumber": []}},
    ],
    ids=["api-error", "no-device", "malformed-device"],
)
async def test_a_failed_device_lookup_does_not_stop_the_import(hass, device_lookup):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 8))
    client.fetch_metering_point_device.configure_mock(**device_lookup)
    await _setup(hass, client)

    response = await _fetch(hass)

    assert response["success"] is True
    stats = await _total_statistics(hass)
    assert [s["state"] for s in stats] == [1.0, 1.0]


@pytest.mark.parametrize(
    ("meter_id", "expected"),
    [
        ("SMS123", "Siemens (Wiener Netze)"),
        (" lgz123 ", "Landis+Gyr (Wiener Netze)"),
        ("ISK123", "ISKRA (Wiener Netze)"),
        ("XYZ123", "Wiener Netze"),
        (None, None),
        ("", None),
    ],
)
def test_the_manufacturer_is_derived_from_the_meter_id(meter_id, expected):
    assert parse_meter_manufacturer(meter_id) == expected


def _requested_roles(client) -> list[str]:
    return [call.args[3] for call in client.fetch_bewegungsdaten.await_args_list]


async def test_a_feed_in_meter_imports_only_feed_in_data(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 8))
    await _setup(hass, client, {**COOKIE_DATA, CONF_METER_TYPE: METER_TYPE_FEED_IN})

    response = await _fetch(hass)

    assert response["success"] is True
    assert _requested_roles(client) == [ROLLE_FEED_IN]
    stats = await _total_statistics(hass, FEED_IN_STATISTIC_ID)
    assert [s["state"] for s in stats] == [1.0, 1.0]


def _community_client(feed_in: list[dict], community: dict[str, list[dict]], participations: list[tuple[str, str]]):
    """Build a client for a feed-in meter whose community feed-in values are keyed by egId."""
    client = _fake_client(feed_in)
    client.fetch_energy_communities.return_value = participations

    async def fetch_bewegungsdaten(token, gp, zpn, rolle, von, bis, eg_id=None):
        return community[eg_id] if eg_id else feed_in

    client.fetch_bewegungsdaten.side_effect = fetch_bewegungsdaten
    return client


async def test_a_feed_in_meter_in_a_community_splits_its_feed_in(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 8),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 8, wert=0.1)},
        [("EG1", "U01T"), ("EG1", "G003")],
    )
    entry = await _setup(hass, client, FEED_IN_DATA)

    response = await _fetch(hass)

    assert response["success"] is True
    community_call = client.fetch_bewegungsdaten.await_args_list[-1]
    assert community_call.args[3] == "U01T"
    assert community_call.args[6] == "EG1"
    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.4, 0.4])
    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == pytest.approx([0.6, 0.6])
    assert hass.data[DOMAIN][entry.entry_id].data["stats_count"] == {
        ROLLE_FEED_IN: 2,
        "feed_in_community": 2,
        "feed_in_grid": 2,
    }


async def test_feed_in_to_several_communities_is_summed(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 4),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1), "EG2": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.05)},
        [("EG1", "U001"), ("EG2", "U01T")],
    )
    await _setup(hass, client, FEED_IN_DATA)

    await _fetch(hass)

    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.6])
    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == pytest.approx([0.4])


async def test_only_hours_every_community_reports_are_imported(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 8),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 8, wert=0.1), "EG2": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.05)},
        [("EG1", "U001"), ("EG2", "U001")],
    )
    await _setup(hass, client, FEED_IN_DATA)

    await _fetch(hass)

    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.6])
    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == pytest.approx([0.4])


async def test_a_community_without_any_data_does_not_block_the_others(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 4),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1), "EG2": []},
        [("EG1", "U001"), ("EG2", "U001")],
    )
    entry = await _setup(hass, client, FEED_IN_DATA)

    response = await _fetch(hass)

    assert response["success"] is True
    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.4])
    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == pytest.approx([0.6])
    assert hass.data[DOMAIN][entry.entry_id].data["stats_count"][ROLLE_FEED_IN] == 1


async def test_a_community_listing_both_roles_uses_the_one_with_data(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4))
    client.fetch_energy_communities.return_value = [("EG1", "U001"), ("EG1", "U01T")]

    async def fetch_bewegungsdaten(token, gp, zpn, rolle, von, bis, eg_id=None):
        if eg_id is None:
            return _quarter_hours(LOCAL_MIDNIGHT, 4)
        return _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1) if rolle == "U01T" else []

    client.fetch_bewegungsdaten.side_effect = fetch_bewegungsdaten
    await _setup(hass, client, FEED_IN_DATA)

    await _fetch(hass)

    assert _requested_roles(client) == [ROLLE_FEED_IN, "U001", "U01T"]
    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.4])


async def test_the_grid_rest_skips_hours_without_community_data_and_is_never_negative(hass):
    feed_in = _quarter_hours(LOCAL_MIDNIGHT, 8)
    community = _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.3)
    await _setup(hass, _community_client(feed_in, {"EG1": community}, [("EG1", "U001")]), FEED_IN_DATA)

    await _fetch(hass)

    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == [0.0]


async def test_a_feed_in_meter_outside_any_community_gets_no_community_statistics(hass):
    client = _community_client(_quarter_hours(LOCAL_MIDNIGHT, 4), {}, [("EG1", "G003")])
    entry = await _setup(hass, client, FEED_IN_DATA)

    response = await _fetch(hass)

    assert response["success"] is True
    assert _requested_roles(client) == [ROLLE_FEED_IN]
    assert hass.data[DOMAIN][entry.entry_id].data["stats_count"] == {ROLLE_FEED_IN: 1}


async def test_a_failed_community_lookup_does_not_fail_the_feed_in_import(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4))
    client.fetch_energy_communities.side_effect = ApiError("HTTP 500")
    await _setup(hass, client, FEED_IN_DATA)

    response = await _fetch(hass)

    assert response["success"] is True
    assert [s["state"] for s in await _total_statistics(hass, FEED_IN_STATISTIC_ID)] == [1.0]


async def test_a_failed_community_fetch_flags_the_run_and_imports_no_partial_sum(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 4),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1)},
        [("EG1", "U001"), ("EG2", "U001")],
    )
    fetch = client.fetch_bewegungsdaten.side_effect

    async def failing_for_eg2(*args):
        if args[6:] == ("EG2",):
            raise ApiError("HTTP 500")
        return await fetch(*args)

    client.fetch_bewegungsdaten.side_effect = failing_for_eg2
    await _setup(hass, client, FEED_IN_DATA)

    response = await _fetch(hass)

    assert response["success"] is False
    assert response["error"] == "Failed to fetch role(s): U001"
    assert await _total_statistics(hass, COMMUNITY_STATISTIC_ID) == []
    assert [s["state"] for s in await _total_statistics(hass, FEED_IN_STATISTIC_ID)] == [1.0]


async def test_a_partial_import_on_one_of_several_meters_is_not_reported_as_success(hass):
    await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4)))
    failing = _community_client(_quarter_hours(LOCAL_MIDNIGHT, 4), {}, [("EG1", "U001")])
    fetch = failing.fetch_bewegungsdaten.side_effect

    async def failing_for_communities(*args):
        if args[6:]:
            raise ApiError("HTTP 500")
        return await fetch(*args)

    failing.fetch_bewegungsdaten.side_effect = failing_for_communities
    await _setup(hass, failing, {**FEED_IN_DATA, CONF_ZAEHLPUNKTNUMMER: "AT0010000000000000001000087654321"})

    response = await _fetch(hass)

    assert [meter["success"] for meter in response["meters"]] == [True, False]
    assert response["success"] is False


async def test_several_meters_that_all_import_report_success(hass):
    await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4)))
    await _setup(
        hass,
        _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4)),
        {**FEED_IN_DATA, CONF_ZAEHLPUNKTNUMMER: "AT0010000000000000001000087654321"},
    )

    response = await _fetch(hass)

    assert response["success"] is True
    assert len(response["meters"]) == 2


async def test_community_feed_in_is_not_imported_when_the_feed_in_fetch_fails(hass):
    client = _community_client([], {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1)}, [("EG1", "U001")])
    fetch = client.fetch_bewegungsdaten.side_effect

    async def failing_for_feed_in(*args):
        if not args[6:]:
            raise ApiError("HTTP 500")
        return await fetch(*args)

    client.fetch_bewegungsdaten.side_effect = failing_for_feed_in
    await _setup(hass, client, FEED_IN_DATA)

    with pytest.raises(HomeAssistantError, match="E002"):
        await _fetch(hass)

    client.fetch_energy_communities.assert_not_awaited()
    assert await _total_statistics(hass, COMMUNITY_STATISTIC_ID) == []


async def test_community_hours_follow_the_hours_the_feed_in_reports(hass):
    client = _community_client(
        _quarter_hours(LOCAL_MIDNIGHT, 4),
        {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 8, wert=0.1)},
        [("EG1", "U001")],
    )
    await _setup(hass, client, FEED_IN_DATA)

    await _fetch(hass)

    assert [s["state"] for s in await _total_statistics(hass, COMMUNITY_STATISTIC_ID)] == pytest.approx([0.4])
    assert [s["state"] for s in await _total_statistics(hass, GRID_STATISTIC_ID)] == pytest.approx([0.6])


async def test_an_empty_feed_in_response_skips_the_community_import(hass):
    client = _community_client([], {"EG1": _quarter_hours(LOCAL_MIDNIGHT, 4, wert=0.1)}, [("EG1", "U001")])
    await _setup(hass, client, FEED_IN_DATA)

    await _fetch(hass)

    client.fetch_energy_communities.assert_not_awaited()
    assert await _total_statistics(hass, COMMUNITY_STATISTIC_ID) == []


async def test_a_consumption_meter_does_not_look_up_communities(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4))
    await _setup(hass, client)

    await _fetch(hass)

    client.fetch_energy_communities.assert_not_awaited()


async def test_the_feed_in_statistic_has_a_readable_name(hass):
    await _setup(
        hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4)), {**COOKIE_DATA, CONF_METER_TYPE: METER_TYPE_FEED_IN}
    )

    await _fetch(hass)
    await async_wait_recording_done(hass)

    metadata = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={FEED_IN_STATISTIC_ID})
    )
    assert metadata[FEED_IN_STATISTIC_ID][1]["name"] == "Smart Meter Feed In"


async def test_an_entry_without_a_meter_type_imports_consumption(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 8))
    await _setup(hass, client)

    await _fetch(hass)

    assert _requested_roles(client) == ROLES


async def test_cumulative_sum_keeps_growing_across_local_midnight(hass):
    """The sum is one monotonically increasing series; it never resets at midnight.

    The Energy Dashboard derives per-day consumption from the sum's differences
    and groups by local day itself, so no reset is needed -- and the README must
    not claim one happens.
    """
    await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT - timedelta(hours=2), 16)))

    await _fetch(hass)

    stats = await _total_statistics(hass)
    assert [s["sum"] for s in stats] == [1.0, 2.0, 3.0, 4.0]


async def test_a_later_fetch_continues_from_the_stored_sum(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4))
    await _setup(hass, client)
    await _fetch(hass)
    await async_wait_recording_done(hass)

    client.fetch_bewegungsdaten.return_value = _quarter_hours(LOCAL_MIDNIGHT + timedelta(hours=1), 4)
    await _fetch(hass)

    stats = await _total_statistics(hass)
    assert [s["sum"] for s in stats] == [1.0, 2.0]


@pytest.mark.parametrize("messwert", [None, "n/a", "nan"])
async def test_an_unusable_meter_reading_does_not_fail_a_successful_import(hass, messwert):
    """Before the guard, float(None) raised after the statistics were already written."""
    entry = await _setup(hass, _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4), readings=[{"messwert": messwert}]))

    response = await _fetch(hass)

    assert response["success"] is True
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data["meter_reading"] is None
    assert coordinator.data["stats_count"] == dict.fromkeys(ROLES, 1)


async def test_a_non_numeric_value_does_not_fail_the_import(hass):
    values = _quarter_hours(LOCAL_MIDNIGHT, 4)
    values[2]["wert"] = "n/a"
    await _setup(hass, _fake_client(values))

    response = await _fetch(hass)

    assert response["success"] is True
    assert [s["state"] for s in await _total_statistics(hass)] == [0.75]


async def test_a_meter_reading_api_error_is_tolerated(hass):
    client = _fake_client(_quarter_hours(LOCAL_MIDNIGHT, 4))
    client.fetch_meter_reading.side_effect = ApiError("HTTP 500")
    entry = await _setup(hass, client)

    response = await _fetch(hass)

    assert response["success"] is True
    assert hass.data[DOMAIN][entry.entry_id].data["meter_reading"] is None


async def test_expired_credentials_start_a_reauth_flow(hass):
    """A service-triggered fetch that fails to authenticate must surface a reauth.

    Core's `async_start_reauth_if_available` returns silently when the flow has no
    `async_step_reauth`; this asserts the flow now exists and gets started.
    """
    entry = await _setup(hass, _fake_client([], auth_error=AuthenticationError("cookie expired")))

    with pytest.raises(HomeAssistantError, match="cookie expired"):
        await _fetch(hass)
    await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [(f["context"]["source"], f["context"]["entry_id"]) for f in flows] == [(SOURCE_REAUTH, entry.entry_id)]


async def test_each_entry_gets_its_own_session(hass):
    """Entries must not share a cookie jar: one account's SSO session must not ride another's."""
    with patch("custom_components.wiener_netze_smart_meter.WienerNetzeApiClient", return_value=_fake_client([])) as cls:
        for zp in ("AT0010000000000000001000012345678", "AT0020000000000000001000012345678"):
            entry = make_entry({**COOKIE_DATA, CONF_ZAEHLPUNKTNUMMER: zp})
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

    sessions = [call.args[0] for call in cls.call_args_list]
    assert len(sessions) == 2
    assert sessions[0] is not sessions[1]


async def test_unload_closes_the_entrys_session(hass):
    """The private session must not outlive its config entry."""
    with patch("custom_components.wiener_netze_smart_meter.WienerNetzeApiClient", return_value=_fake_client([])) as cls:
        entry = make_entry(COOKIE_DATA)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        session = cls.call_args.args[0]

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert session.closed
