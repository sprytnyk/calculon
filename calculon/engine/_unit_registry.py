from pint import UnitRegistry

registry = UnitRegistry(autoconvert_offset_to_baseunit=True)
for prefix in ("", "kilo", "mega", "giga", "tera"):
    registry.define(f"{prefix}bit_per_second = {prefix}bit / second")
    registry.define(f"{prefix}byte_per_second = {prefix}byte / second")
registry.define("night = day")
registry.define("year = 365.2425 * day = a = yr = julian_year")
registry.define("decade_of_years = 10 * year")
