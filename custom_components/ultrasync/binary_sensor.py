"""Support for UltraSync zones and faults as binary sensors."""

from typing import Any, Optional

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from ultrasync.common import NX595EVendor, ZoneStatus

from .const import DATA_COORDINATOR, DEFAULT_NAME, DOMAIN
from .coordinator import UltraSyncDataUpdateCoordinator
from .entity import UltraSyncEntity

# The sensor problems the library flags on an area, as shown to the user
SENSOR_PROBLEMS = {
    "trouble": "Sensor Trouble",
    "tamper": "Sensor Tamper",
    "low_battery": "Sensor Low Battery",
    "supervision": "Sensor Supervision",
}

# One sensor for each of these: its key, name, device class, category, and the
# word a fault must contain (None means any fault)
FAULT_SENSORS = (
    (
        "low_battery",
        "Battery",
        BinarySensorDeviceClass.BATTERY,
        EntityCategory.DIAGNOSTIC,
        "battery",
    ),
    ("tamper", "Tamper", BinarySensorDeviceClass.TAMPER, None, "tamper"),
    (
        "trouble",
        "System fault",
        BinarySensorDeviceClass.PROBLEM,
        EntityCategory.DIAGNOSTIC,
        None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the UltraSync zone and fault binary sensors."""
    coordinator: UltraSyncDataUpdateCoordinator = hass.data[DOMAIN][
        entry.entry_id
    ][DATA_COORDINATOR]

    # The first poll has already run, so the panel's zones are known
    entry_name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    entities: list[BinarySensorEntity] = [
        UltraSyncZoneBinarySensor(coordinator, entry.entry_id, entry_name, zone)
        for zone in coordinator.zones
    ]
    entities.extend(
        UltraSyncFaultBinarySensor(coordinator, entry.entry_id, entry_name, *fault)
        for fault in FAULT_SENSORS
    )
    async_add_entities(entities)


class UltraSyncZoneBinarySensor(UltraSyncEntity, BinarySensorEntity):
    """One UltraSync zone: on while the zone is open or triggered."""

    def __init__(
        self,
        coordinator: UltraSyncDataUpdateCoordinator,
        entry_id: str,
        entry_name: str,
        zone: dict[str, Any],
    ) -> None:
        """Initialize the binary sensor for one zone."""

        # The zone's position on the panel (starting at 0)
        self._bank = zone["bank"]
        self._attr_unique_id = f"{entry_id}_zone_binary_{self._bank}"

        zone_name = (zone.get("name") or "").strip() or f"Zone {self._bank + 1}"

        super().__init__(
            coordinator=coordinator,
            entry_id=entry_id,
            entry_name=entry_name,
            name=f"{entry_name} {zone_name}",
        )

    @property
    def _zone(self) -> Optional[dict[str, Any]]:
        """Return this zone from the latest poll, if the panel still has it."""
        # Look the zone up by bank; the list is rebuilt on every poll
        return next(
            (z for z in self.coordinator.zones if z["bank"] == self._bank), None
        )

    @property
    def available(self) -> bool:
        """Return False when the panel can't be read or dropped this zone."""
        return super().available and self._zone is not None

    @property
    def is_on(self) -> Optional[bool]:
        """Return True when the zone is open or triggered."""
        zone = self._zone
        if zone is None:
            return None

        # NX-596 panels report an open zone as its own flag. Their status text
        # can't be used, since an open zone that is also in alarm reads "Alarm".
        fault = zone.get("states", {}).get("fault")
        if fault is not None:
            return fault

        return zone.get("status") == ZoneStatus.NOT_READY

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the panel's own status text for the zone."""
        zone = self._zone
        return {"status": zone.get("status")} if zone else {}


class UltraSyncFaultBinarySensor(UltraSyncEntity, BinarySensorEntity):
    """A kind of fault: on while the panel or one of its sensors has it."""

    def __init__(
        self,
        coordinator: UltraSyncDataUpdateCoordinator,
        entry_id: str,
        entry_name: str,
        key: str,
        name: str,
        device_class: BinarySensorDeviceClass,
        category: Optional[EntityCategory],
        word: Optional[str],
    ) -> None:
        """Initialize the binary sensor for one kind of fault."""
        self._word = word
        self._attr_device_class = device_class
        self._attr_entity_category = category
        self._attr_unique_id = f"{entry_id}_problem_{key}"

        super().__init__(
            coordinator=coordinator,
            entry_id=entry_id,
            entry_name=entry_name,
            name=f"{entry_name} {name}",
        )

    @property
    def _faults(self) -> list[str]:
        """Return the current faults of this kind."""
        faults = list(self.coordinator.system_faults or [])
        for area in self.coordinator.areas:
            states = area.get("states", {})
            faults.extend(
                f"{area['name']}: {text}"
                for key, text in SENSOR_PROBLEMS.items()
                if states.get(key)
            )

        if self._word is None:
            return faults

        # Skip the area's name, which could contain the word too
        return [f for f in faults if self._word in f.rsplit(": ", 1)[-1].lower()]

    @property
    def is_on(self) -> Optional[bool]:
        """Return True if there is a fault, or None if that isn't known yet."""
        if self._faults:
            return True

        # The panel reports its own faults when an area changes, so they aren't
        # known at first. NX-596 panels never report them.
        if (
            self.coordinator.system_faults is None
            and self.coordinator.hub.vendor != NX595EVendor.UC331
        ):
            return None

        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the faults in the panel's own words."""
        return {"faults": self._faults}
