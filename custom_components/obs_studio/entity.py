"""Base entity for OBS Studio."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SSH_HOST_ENTRY, DOMAIN
from .coordinator import OBSCoordinator


class OBSEntity(CoordinatorEntity[OBSCoordinator]):
    """Base OBS entity: ties device info and unique ID to the coordinator."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OBSCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"

    @property
    def device_info(self) -> DeviceInfo:
        entry = self.coordinator.config_entry
        data = self.coordinator.data
        return DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="OBS Project",
            model="OBS Studio",
            sw_version=data.obs_version if data else None,
            hw_version=data.platform_description if data else None,
            **ssh_host_via_device(self.hass, entry.data.get(CONF_SSH_HOST_ENTRY)),
        )


def ssh_host_via_device(hass, entry_id: str | None) -> dict[str, Any]:
    """Return DeviceInfo keys linking to the SSH Host device it goes through."""
    if not entry_id:
        return {}
    registry = dr.async_get(hass)
    identifier = ("ssh_host", entry_id)
    if hasattr(registry, "async_get_device_by_identifier"):  # HA 2026.12+
        device = registry.async_get_device_by_identifier(identifier, entry_id)
    else:
        device = registry.async_get_device(identifiers={identifier})
    if device is None:
        return {}
    # HA 2026.12 links by device id; older versions take the identifier.
    if "via_device_id" in DeviceInfo.__annotations__:
        return {"via_device_id": device.id}
    return {"via_device": ("ssh_host", entry_id)}
