"""Prometheus Binary Sensor component."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import voluptuous as vol

from homeassistant.components.binary_sensor import (
    PLATFORM_SCHEMA as BINARY_SENSOR_PLATFORM_SCHEMA,
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import (
    CONF_DEVICE_CLASS,
    CONF_NAME,
    CONF_UNIQUE_ID,
    CONF_URL,
    CONF_VALUE_TEMPLATE,
    CONF_SCAN_INTERVAL,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import Prometheus, PrometheusCoordinator

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback
    from homeassistant.helpers.template import Template
    from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

    from . import QueryResult

from .const import (
    CONF_EXPR,
    CONF_HEADERS,
    CONF_QUERIES,
    DEFAULT_URL,
    DEFAULT_SCAN_INTERVAL,
)

_QUERY_SCHEMA: Final = vol.Schema(
    {
        vol.Required(CONF_NAME): cv.string,
        vol.Optional(CONF_UNIQUE_ID): cv.string,
        vol.Required(CONF_EXPR): cv.string,
        vol.Optional(CONF_VALUE_TEMPLATE): cv.template,
        vol.Optional(CONF_DEVICE_CLASS): vol.Coerce(BinarySensorDeviceClass),
    }
)

PLATFORM_SCHEMA: Final = BINARY_SENSOR_PLATFORM_SCHEMA.extend(
    {
        vol.Optional(CONF_URL, default=DEFAULT_URL): cv.string,
        vol.Optional(CONF_HEADERS): vol.Schema({cv.string: cv.string}),
        vol.Required(CONF_QUERIES): [_QUERY_SCHEMA],
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): cv.time_period,
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
):
    """Set up the sensor platform."""
    session = async_get_clientsession(hass)
    url = config[CONF_URL]
    headers = config.get(CONF_HEADERS)
    scan_interval = config[CONF_SCAN_INTERVAL]
    prometheus = Prometheus(url, session, headers)
    coordinator = PrometheusCoordinator(hass, None, prometheus, scan_interval)

    async_add_entities(
        new_entities=[
            PrometheusBinarySensor(
                coordinator=coordinator,
                unique_id=query.get(CONF_UNIQUE_ID),
                device_name=query[CONF_NAME],
                expression=query[CONF_EXPR],
                value_template=query.get(CONF_VALUE_TEMPLATE),
                device_class=query.get(CONF_DEVICE_CLASS),
            )
            for query in config[CONF_QUERIES]
        ],
        update_before_add=True,
    )


class PrometheusBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Sensor entity representing the result of a PromQL expression."""

    def __init__(
        self,
        *,
        coordinator: PrometheusCoordinator,
        unique_id: str | None,
        device_name: str,
        expression: str,
        value_template: Template,
        device_class: BinarySensorDeviceClass | None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, context=expression)
        coordinator.register_query(expression)
        self._value_template = value_template

        self._attr_device_class = device_class
        self._attr_name = device_name
        self._attr_unique_id = unique_id

    def _handle_coordinator_update(self) -> None:
        """Update state from coordinator."""
        result: QueryResult = self.coordinator.data[self.coordinator_context]
        self._attr_available = result.error is None

        # Nuke value if sensor becomes unavailable
        if not self._attr_available:
            self._attr_is_on = None

        # Naive bool cast without template
        elif self._value_template is None:
            self._attr_is_on = bool(result.value)

        # Evaluate template
        else:
            render_result = self._value_template.async_render(
                variables=dict(value=result.value)
            )

            if render_result is not None:
                self._attr_is_on = bool(render_result)
            else:
                self._attr_is_on = None

        self.async_write_ha_state()
