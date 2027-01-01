"""Validated Home Assistant action for opt-in DP127 room cleaning."""

from __future__ import annotations

import asyncio

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .room_control import RoomControlError, resolve_rooms

SERVICE = "clean_rooms"
SCHEMA = vol.Schema(
    {
        vol.Exclusive("room_ids", "selection"): vol.All(
            cv.ensure_list, [int], vol.Length(min=1, max=32)
        ),
        vol.Exclusive("room_names", "selection"): vol.All(
            cv.ensure_list, [cv.string], vol.Length(min=1, max=32)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)


def register_room_service(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE):
        return

    async def clean_rooms(call: ServiceCall) -> None:
        wanted = call.data.get("entry_id")
        hubs = [
            entry.runtime_data
            for entry in hass.config_entries.async_entries(DOMAIN)
            if getattr(entry, "runtime_data", None) is not None
            and getattr(entry.runtime_data, "connected", False)
            and entry.runtime_data.connection.room_control.enabled
            and (wanted is None or entry.entry_id == wanted)
        ]
        if len(hubs) != 1:
            raise HomeAssistantError("Select exactly one connected, enabled vacuum.")
        hub = hubs[0]
        try:
            if "room_names" in call.data:
                ids = resolve_rooms(hub.visible_rooms, call.data["room_names"])
            elif "room_ids" in call.data:
                ids = call.data["room_ids"]
            else:
                raise RoomControlError("Specify room_names or room_ids.")
            if not all(i in hub.visible_rooms for i in ids):
                raise RoomControlError("Room is unknown or hidden.")
            future = hub.connection.room_control.request(ids)
            await asyncio.wait_for(asyncio.wrap_future(future), timeout=15)
        except RoomControlError as err:
            raise HomeAssistantError(str(err)) from None
        except TimeoutError:
            raise HomeAssistantError(
                "Delivery uncertain; check the vacuum before making another request."
            ) from None

    hass.services.async_register(DOMAIN, SERVICE, clean_rooms, schema=SCHEMA)
