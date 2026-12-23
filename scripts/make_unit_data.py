"""Generate the conversion data for the linear units Calculon understands."""

from pathlib import Path

from calculon.engine import units
from calculon.engine._unit_registry import registry

TARGET = Path(__file__).resolve().parent.parent / "calculon" / "engine" / "_unit_data.py"


def mapping_code(mapping: dict) -> str:
    rows = (f"    {key!r}: {value!r},\n" for key, value in mapping.items())
    return "{\n" + "".join(rows).replace("'", '"') + "}"


def unit_expressions() -> dict[str, str]:
    atoms = set(units.NAMES.values()) | set(units.SYMBOLS.values())
    rates = set(units.COMPOUND_NAMES)
    expressions = {}
    for atom in atoms:
        expressions[atom] = units._pint_expr(((atom, 1),))
        if registry.Unit(units._pint(atom)).dimensionality == registry.meter.dimensionality:
            for period in ("second", "minute", "hour"):
                rates.add(((atom, 1), (period, -1)))
    for rate in rates:
        name = units._linear_unit(rate)
        if name is None:
            raise ValueError(f"No linear unit name for {rate}")
        expressions[name] = units._pint_expr(rate)
    return expressions


def main() -> None:
    expressions = unit_expressions()
    data = {}
    for atom in sorted(expressions):
        name = units._pint(atom)
        dimensions = tuple(sorted(registry.Unit(name).dimensionality.items()))
        scale = None if atom in units.TEMPERATURES else registry.get_root_units(name)[0]
        data[atom] = (dimensions, scale)

    overrides = {}
    checked = 0
    for src, (src_dimensions, src_scale) in data.items():
        for dst, (dst_dimensions, dst_scale) in data.items():
            if src_scale is None or dst_scale is None or src_dimensions != dst_dimensions:
                continue
            src_name, dst_name = units._pint(src), units._pint(dst)
            direct = registry.Quantity(1, src_name).to(dst_name).magnitude
            expression = registry.Quantity(1, expressions[src]).to(expressions[dst]).magnitude
            expected = f"{direct:.12g}"
            if f"{expression:.12g}" != expected:
                raise ValueError(f"Pint converts {src} to {dst} differently inside expressions")
            if f"{src_scale / dst_scale:.12g}" != expected:
                overrides[src, dst] = expected
            checked += 1

    TARGET.write_text(
        '"""Unit definitions from Pint. Regenerate with python -m scripts.make_unit_data."""\n'
        "\n"
        f"UNIT_DATA = {mapping_code(data)}\n"
        f"\nFACTOR_OVERRIDES = {mapping_code(overrides)}\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(data)} units and checked {checked} conversion pairs.")


if __name__ == "__main__":
    main()
