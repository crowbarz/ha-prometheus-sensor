from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Final, Optional
from urllib.parse import urljoin

import aiohttp

from homeassistant.const import STATE_PROBLEM, STATE_UNKNOWN
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.reload import async_setup_reload_service
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS

_LOGGER: Final = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the prometheus-sensor integration."""
    await async_setup_reload_service(hass, DOMAIN, PLATFORMS)
    return True


@dataclass(frozen=True)
class QueryResult:
    value: Optional[float] = None
    error: Optional[str] = None


class Prometheus:
    """Wrapper for Prometheus API Requests."""

    def __init__(
        self,
        url: str,
        session: aiohttp.ClientSession,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """Initialize the Prometheus API wrapper."""
        self._session = session
        self._url = urljoin(f"{url}/", "api/v1/query")
        self._headers = headers

    async def query(self, expr: str) -> QueryResult:
        """Query expression response."""
        try:
            response = await self._session.get(
                self._url, params={"query": expr}, headers=self._headers
            )
        except aiohttp.ClientError as error:
            _LOGGER.error("Error querying %s: %s", self._url, error)
            return QueryResult(error=STATE_PROBLEM)

        if response.status != 200:
            _LOGGER.error(
                "Unexpected HTTP status code %s for expression '%s'",
                response.status,
                expr,
            )
            return QueryResult(error=STATE_UNKNOWN)

        try:
            result = (await response.json())["data"]["result"]
        except (ValueError, KeyError) as error:
            _LOGGER.error("Invalid query response: %s", error)
            return QueryResult(error=STATE_UNKNOWN)

        if not result:
            _LOGGER.error("Expression '%s' yielded no result", expr)
            return QueryResult(error=STATE_PROBLEM)
        elif len(result) > 1:
            _LOGGER.error("Expression '%s' yielded multiple metrics", expr)
            return QueryResult(error=STATE_PROBLEM)

        value = float(result[0]["value"][1])

        _LOGGER.debug("Expression '%s' yields result %f", expr, value)

        return QueryResult(value)


class PrometheusCoordinator(DataUpdateCoordinator):
    """Coordinator for Prometheus API Requests."""

    def __init__(
        self,
        hass,
        config_entry: ConfigEntry,
        url: str,
        headers: str,
        scan_interval: timedelta,
    ):
        """Initialize Prometheus coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=config_entry.title if config_entry else DOMAIN,
            config_entry=config_entry,
            update_interval=scan_interval,
            always_update=False,
        )
        session = async_get_clientsession(hass)
        self._prometheus = Prometheus(url, session, headers)
        self.data = {}

    def register_query(self, expression: str):
        """Register a query."""
        self.data.setdefault(expression, QueryResult(error=STATE_UNKNOWN))

    async def _async_update_data(self):
        """Execute all PromQL queries."""
        return { exp: await self._prometheus.query(exp) for exp in self.data.keys() }
