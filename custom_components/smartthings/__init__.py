"""Support for SmartThings Cloud."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta
from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, cast

from pysmartthings import (
    Attribute,
    Capability,
    Device,
    DeviceEvent,
    Scene,
    SmartThings,
    SmartThingsAuthenticationFailedError,
    SmartThingsSinkError,
    SmartThingsConnectionError,
    SmartThingsForbiddenError,
    SmartThingsQuotaExceededError,
    Subscription,
    Status,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_ACCESS_TOKEN,
    CONF_TOKEN,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, OAuth2TokenRequestBaseError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_entry_oauth2_flow import (
    OAuth2Session,
    async_get_config_entry_implementation,
)

from .const import (
    MANAGE_PLANS_URL,
    CONF_LOCATION_ID,
    CONF_SUBSCRIPTION_ID,
    DOMAIN,
    EVENT_BUTTON,
    MAIN,
    OLD_DATA,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class SmartThingsData:
    """Define an object to hold SmartThings data."""

    devices: dict[str, FullDevice]
    scenes: dict[str, Scene]
    client: SmartThings
    subscription_task: asyncio.Task[None]


@dataclass
class FullDevice:
    """Define an object to hold device data."""

    device: Device
    status: dict[str, dict[Capability | str, dict[Attribute | str, Status]]]


type SmartThingsConfigEntry = ConfigEntry[SmartThingsData]

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,    
    Platform.CLIMATE,
    Platform.COVER,
    Platform.FAN,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SCENE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


TOKEN_CHECK_INTERVAL = timedelta(minutes=1)


def _quota_exceeded_not_ready() -> ConfigEntryNotReady:
    """Build a retryable setup error explaining the quota problem."""
    return ConfigEntryNotReady(
        translation_domain=DOMAIN,
        translation_key="quota_exceeded",
        translation_placeholders={"manage_plans_url": MANAGE_PLANS_URL},
    )


async def _async_replace_subscription(
    client: SmartThings, entry: SmartThingsConfigEntry
) -> Subscription:
    """Delete the stale subscription and create a new one, translating failures."""
    if (old_identifier := entry.data.get(CONF_SUBSCRIPTION_ID)) is not None:
        _LOGGER.debug("Trying to delete old subscription %s", old_identifier)
        try:
            await client.delete_subscription(old_identifier)
        except SmartThingsConnectionError as err:
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="delete_subscription_error",
                translation_placeholders={"error": str(err)},
            ) from err
        except SmartThingsQuotaExceededError as err:
            raise _quota_exceeded_not_ready() from err
        except SmartThingsAuthenticationFailedError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="authentication_failed"
            ) from err
        except SmartThingsForbiddenError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="entitlement_required"
            ) from err

    _LOGGER.debug("Trying to create a new subscription")
    try:
        subscription = await client.create_subscription(
            entry.data[CONF_LOCATION_ID],
        )
    except SmartThingsQuotaExceededError as err:
        raise _quota_exceeded_not_ready() from err
    except (SmartThingsConnectionError, SmartThingsSinkError) as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="create_subscription_error",
            translation_placeholders={"error": str(err)},
        ) from err
    except SmartThingsAuthenticationFailedError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="authentication_failed"
        ) from err
    except SmartThingsForbiddenError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="entitlement_required"
        ) from err
    return subscription


async def async_setup_entry(hass: HomeAssistant, entry: SmartThingsConfigEntry) -> bool:
    """Initialize config entry which represents an installed SmartApp."""
    # The oauth smartthings entry will have a token, older ones are version 3
    # after migration but still require reauthentication
    if CONF_TOKEN not in entry.data:
        raise ConfigEntryAuthFailed("Config entry missing token")
    implementation = await async_get_config_entry_implementation(hass, entry)
    session = OAuth2Session(hass, entry, implementation)

    await session.async_ensure_token_valid()

    client = SmartThings(session=async_get_clientsession(hass))

    async def _refresh_token() -> str:
        await session.async_ensure_token_valid()
        token = session.token[CONF_ACCESS_TOKEN]
        if TYPE_CHECKING:
            assert isinstance(token, str)
        return token

    client.refresh_token_function = _refresh_token

    refresh_failing = False

    # The event stream makes no requests, so nothing else refreshes the token,
    # and SmartThings stops delivering events once it has expired.
    async def _async_keep_token_valid(_: datetime) -> None:
        nonlocal refresh_failing
        try:
            await session.async_ensure_token_valid()
        except (OAuth2TokenRequestBaseError, TimeoutError) as err:
            if not refresh_failing:
                _LOGGER.warning("Error refreshing the token: %s", err)
            refresh_failing = True
        else:
            refresh_failing = False

    entry.async_on_unload(
        async_track_time_interval(hass, _async_keep_token_valid, TOKEN_CHECK_INTERVAL)
    )

    def _handle_max_connections() -> None:
        _LOGGER.debug("We hit the limit of max connections")
        hass.config_entries.async_schedule_reload(entry.entry_id)

    client.max_connections_reached_callback = _handle_max_connections

    def _handle_new_subscription_identifier(identifier: str | None) -> None:
        """Handle a new subscription identifier."""
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_SUBSCRIPTION_ID: identifier,
            },
        )
        if identifier is not None:
            _LOGGER.debug("Updating subscription ID to %s", identifier)
        else:
            _LOGGER.debug("Removing subscription ID")

    client.new_subscription_id_callback = _handle_new_subscription_identifier

    subscription = await _async_replace_subscription(client, entry)
    subscription_id = subscription.subscription_id
    _handle_new_subscription_identifier(subscription_id)

    async def _async_subscribe() -> None:
        try:
            await client.subscribe(
                entry.data[CONF_LOCATION_ID],
                subscription,
            )
        except (
            SmartThingsForbiddenError,
            SmartThingsAuthenticationFailedError,
        ):
            entry.async_start_reauth_if_available(hass)

    subscription_task = entry.async_create_background_task(
        hass,
        _async_subscribe(),
        "smartthings_socket",
    )
    device_status: dict[str, FullDevice] = {}
    try:
        devices = await client.get_devices()
        for device in devices:
            status = process_status(await client.get_device_status(device.device_id))
            device_status[device.device_id] = FullDevice(device=device, status=status)
    except (SmartThingsAuthenticationFailedError, SmartThingsForbiddenError) as err:
        raise ConfigEntryAuthFailed from err
    except SmartThingsConnectionError as err:
        raise ConfigEntryNotReady from err
    except SmartThingsQuotaExceededError as err:
        raise _quota_exceeded_not_ready() from err

    try:
        scenes = {
            scene.scene_id: scene
            for scene in await client.get_scenes(location_id=entry.data[CONF_LOCATION_ID])
        }
    except (SmartThingsAuthenticationFailedError, SmartThingsForbiddenError) as err:
        raise ConfigEntryAuthFailed from err
    except SmartThingsConnectionError as err:
        raise ConfigEntryNotReady from err
    except SmartThingsQuotaExceededError as err:
        raise _quota_exceeded_not_ready() from err

    entry.runtime_data = SmartThingsData(
        devices={
            device_id: device
            for device_id, device in device_status.items()
            if MAIN in device.status
        },
        client=client,
        scenes=scenes,
        subscription_task=subscription_task,
    )

    def handle_button_press(event: DeviceEvent) -> None:
        """Handle a button press."""
        if (
            event.capability is Capability.BUTTON
            and event.attribute is Attribute.BUTTON
        ):
            hass.bus.async_fire(
                EVENT_BUTTON,
                {
                    "component_id": event.component_id,
                    "device_id": event.device_id,
                    "location_id": event.location_id,
                    "value": event.value,
                    "name": entry.runtime_data.devices[event.device_id].device.label,
                    "data": event.data,
                },
            )

    entry.async_on_unload(
        client.add_unspecified_device_event_listener(handle_button_press)
    )

    async def _handle_shutdown(_: Event) -> None:
        """Handle shutdown."""
        await _async_stop_subscription(entry)

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _handle_shutdown)
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    device_registry = dr.async_get(hass)
    device_entries = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    for device_entry in device_entries:
        device_id = next(
            identifier[1]
            for identifier in device_entry.identifiers
            if identifier[0] == DOMAIN
        )
        if device_id in entry.runtime_data.devices:
            continue
        device_registry.async_update_device(
            device_entry.id, remove_config_entry_id=entry.entry_id
        )

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SmartThingsConfigEntry
) -> bool:
    """Unload a config entry."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await _async_stop_subscription(entry)
    return True


async def _async_stop_subscription(entry: SmartThingsConfigEntry) -> None:
    client = entry.runtime_data.client
    task = entry.runtime_data.subscription_task
    if not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    if (subscription_id := entry.data.get(CONF_SUBSCRIPTION_ID)) is not None:
        with contextlib.suppress(SmartThingsConnectionError, SmartThingsQuotaExceededError,
                                 SmartThingsForbiddenError, SmartThingsAuthenticationFailedError):
            await client.delete_subscription(subscription_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Handle config entry migration."""

    if entry.version < 3:
        # We keep the old data around, so we can use that to clean up the webhook in the future
        hass.config_entries.async_update_entry(
            entry, version=3, data={OLD_DATA: dict(entry.data)}
        )

    if entry.minor_version < 3:
        # Custom entity IDs deliberately remain unchanged.
        hass.config_entries.async_update_entry(entry, minor_version=3)

    return True


KEEP_CAPABILITY_QUIRK: dict[
    Capability | str, Callable[[dict[Attribute | str, Status]], bool]
] = {
    Capability.DRYER_OPERATING_STATE: (
        lambda status: status[Attribute.SUPPORTED_MACHINE_STATES].value is not None
    ),
    Capability.WASHER_OPERATING_STATE: (
        lambda status: status[Attribute.SUPPORTED_MACHINE_STATES].value is not None
    ),
    Capability.DEMAND_RESPONSE_LOAD_CONTROL: lambda _: True,
}


def process_status(
    status: dict[str, dict[Capability | str, dict[Attribute | str, Status]]],
) -> dict[str, dict[Capability | str, dict[Attribute | str, Status]]]:
    """Remove disabled capabilities from status."""
    if (main_component := status.get(MAIN)) is None:
        return status
    if (
        disabled_capabilities_capability := main_component.get(
            Capability.CUSTOM_DISABLED_CAPABILITIES
        )
    ) is not None:
        disabled_capabilities = cast(
            list[Capability | str],
            disabled_capabilities_capability[Attribute.DISABLED_CAPABILITIES].value,
        )
        if disabled_capabilities is not None:
            for capability in disabled_capabilities:
                if capability in main_component and (
                    capability not in KEEP_CAPABILITY_QUIRK
                    or not KEEP_CAPABILITY_QUIRK[capability](main_component[capability])
                ):
                    del main_component[capability]
    return status
