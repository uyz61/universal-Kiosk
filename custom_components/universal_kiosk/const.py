"""Constants for Universal Kiosk integration."""

DOMAIN = "universal_kiosk"

CONF_TABLET_ID = "tablet_id"
CONF_TABLET_NAME = "tablet_name"
CONF_PLATFORM_TYPE = "platform_type"
CONF_AGENT_HOST = "agent_host"
CONF_AGENT_PORT = "agent_port"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_DASHBOARD_URL = "dashboard_url"
CONF_BURN_IN_PROTECTION = "burn_in_protection"
CONF_NIGHT_DIMMING = "night_dimming"
CONF_NIGHT_BRIGHTNESS = "night_brightness"
CONF_DAY_BRIGHTNESS = "day_brightness"
CONF_SCREENSAVER_TIMEOUT = "screensaver_timeout"
CONF_CAMERA_WAKE = "camera_wake"
CONF_CAMERA_SENSITIVITY = "camera_sensitivity"
CONF_DEFAULT_VOLUME = "default_volume"
CONF_AUTO_RETURN_SEC = "auto_return_sec"

PLATFORM_WINDOWS = "windows"
PLATFORM_ANDROID = "android"
PLATFORM_IOS = "ios"

DEFAULT_AGENT_PORT = 8765
DEFAULT_DASHBOARD_URL = "/lovelace-wall/0"
DEFAULT_DAY_BRIGHTNESS = 85
DEFAULT_NIGHT_BRIGHTNESS = 12
DEFAULT_SCREENSAVER_TIMEOUT = 180
DEFAULT_CAMERA_SENSITIVITY = 65
DEFAULT_VOLUME = 65
DEFAULT_AUTO_RETURN_SEC = 120

ATTR_TABLET_ID = "tablet_id"
ATTR_BRIGHTNESS = "brightness"
ATTR_URL = "url"
ATTR_MESSAGE = "message"
ATTR_VOLUME = "volume"

SERVICE_SET_BRIGHTNESS = "set_brightness"
SERVICE_SET_VOLUME = "set_volume"
SERVICE_MUTE = "mute"
SERVICE_UNMUTE = "unmute"
SERVICE_PLAY_CHIME = "play_chime"
SERVICE_SCREEN_ON = "screen_on"
SERVICE_SCREEN_OFF = "screen_off"
SERVICE_NAVIGATE = "navigate"
SERVICE_RELOAD = "reload_dashboard"
SERVICE_PLAY_TTS = "play_tts"

PLATFORMS = ["sensor", "binary_sensor", "switch", "number", "button"]
