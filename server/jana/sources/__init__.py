"""Where the data comes from. `transit`, `swiss_transit`, `weather` and `swiss_addresses` are the
only names the rest of the server uses; another provider only has to offer the same functions."""

from jana.sources import (
    open_meteo as weather,
    opentransportdata as swiss_transit,
    swisstopo as swiss_addresses,
    transitous as transit,
)

__all__ = ["swiss_addresses", "swiss_transit", "transit", "weather"]
