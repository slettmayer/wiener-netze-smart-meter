"""Constants for the Wiener Netze Smart Meter integration."""

DOMAIN = "wiener_netze_smart_meter"

# Keycloak OIDC endpoints
AUTHORIZATION_ENDPOINT = "https://log.wien/auth/realms/logwien/protocol/openid-connect/auth"
TOKEN_ENDPOINT = "https://log.wien/auth/realms/logwien/protocol/openid-connect/token"
CLIENT_ID = "wn-smartmeter"
REDIRECT_URI = "https://smartmeter-web.wienernetze.at"
PORTAL_URL = REDIRECT_URI

# Smart Meter API
API_BASE_URL = "https://service.wienernetze.at/sm/api"
METERING_POINTS_ENDPOINT = f"{API_BASE_URL}/user/meteringpoints"
BEWEGUNGSDATEN_ENDPOINT = f"{API_BASE_URL}/user/messwerte/bewegungsdaten"
METER_READING_ENDPOINT = f"{API_BASE_URL}/user/messwerte/meterReading"
ZAEHLPUNKTE_ENDPOINT = f"{API_BASE_URL}/user/zaehlpunkte"

MANUFACTURER_PREFIXES = (
    ("SMS", "Siemens"),
    ("LGZ", "Landis+Gyr"),
    ("ISK", "ISKRA"),
)

# Data roles
ROLLE_TOTAL = "V002"  # Gesamtverbrauch (total consumption)
ROLLE_GRID = "G001"  # Restnetzbezug (grid consumption)
ROLLE_PV = "G003"  # Eigendeckung (PV self-consumption)
ROLLE_FEED_IN = "E002"  # Einspeisung (feed-in to the grid)

ROLES = [ROLLE_TOTAL, ROLLE_GRID, ROLLE_PV]
FEED_IN_ROLES = [ROLLE_FEED_IN]

# Überschuss an die Energiegemeinschaft (feed-in to an energy community). The portal
# reads the role from the meter's community participation, which lists one of these.
COMMUNITY_FEED_IN_ROLES = ("U001", "U01T")

# Statistic names for feed-in to energy communities and for the rest of the feed-in,
# which goes to the grid. The rest has no role of its own: it is E002 minus the
# community share.
STAT_FEED_IN_COMMUNITY = "feed_in_community"
STAT_FEED_IN_GRID = "feed_in_grid"

ROLE_NAMES = {
    ROLLE_TOTAL: "total",
    ROLLE_GRID: "grid",
    ROLLE_PV: "pv",
    ROLLE_FEED_IN: "feed_in",
}

# Meter types
METER_TYPE_CONSUMPTION = "consumption"
METER_TYPE_FEED_IN = "feed_in"

# Auth methods
AUTH_METHOD_COOKIE = "cookie"
AUTH_METHOD_PASSWORD = "password"

# Config keys
CONF_AUTH_METHOD = "auth_method"
CONF_KEYCLOAK_IDENTITY = "keycloak_identity"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_GESCHAEFTSPARTNER = "geschaeftspartner"
CONF_ZAEHLPUNKTNUMMER = "zaehlpunktnummer"
CONF_METER_TYPE = "meter_type"

# Defaults
DEFAULT_FETCH_DAYS = 7

# Service
SERVICE_FETCH_DATA = "fetch_data"
SERVICE_ATTR_DAYS = "days"
