"""Extended CoolProp fluid state pairs, isentropic components, mixtures, and psychrometrics."""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Tuple

_COOLPROP_KEYS = {
    "temperature_c": "T",
    "pressure_pa": "P",
    "vapor_quality": "Q",
    "enthalpy_kj_kg": "Hmass",
    "entropy_kj_kg_k": "Smass",
    "density_kg_m3": "Dmass",
}

_COMPONENT_TYPES = {
    "turbine",
    "expander",
    "compressor",
    "pump",
    "valve",
    "throttle",
    "nozzle",
}


def _finite_float(value: Any, field: str, err_cls: type[Exception]) -> float:
    if isinstance(value, bool):
        raise err_cls("invalid_value", f"{field} must be a number", field=field)
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise err_cls("invalid_value", f"{field} must be a number", field=field) from exc
    if not math.isfinite(num):
        raise err_cls("invalid_value", f"{field} must be finite", field=field)
    return num


def _positive_float(value: Any, field: str, err_cls: type[Exception]) -> float:
    num = _finite_float(value, field, err_cls)
    if num <= 0.0:
        raise err_cls("invalid_value", f"{field} must be positive", field=field)
    return num


def format_coolprop_fluid(
    fluid: str,
    mixture_components: Optional[Mapping[str, float]],
    err_cls: type[Exception],
) -> str:
    """Resolve a CoolProp fluid string or build a HEOS mixture string from mole fractions."""

    if not mixture_components:
        name = str(fluid).strip()
        if not name:
            raise err_cls("missing_input", "fluid is required", field="fluid")
        return name
    parts = []
    total = 0.0
    for species, frac in mixture_components.items():
        sp = str(species).strip()
        if not sp:
            raise err_cls(
                "invalid_composition",
                "mixture species name cannot be empty",
                field="mixture_components",
            )
        x = _finite_float(frac, f"mixture_components.{sp}", err_cls)
        if x < 0.0 or x > 1.0:
            raise err_cls(
                "invalid_composition",
                f"mole fraction for {sp} must be in [0, 1]",
                field="mixture_components",
            )
        if x > 0.0:
            parts.append((sp, x))
            total += x
    if len(parts) < 2:
        raise err_cls(
            "invalid_composition",
            "mixture_components requires at least two positive species",
            field="mixture_components",
        )
    if abs(total - 1.0) > 1e-3:
        raise err_cls(
            "invalid_composition",
            f"mixture_components mole fractions must sum to 1 (got {total:.6g})",
            field="mixture_components",
        )
    normalized = [f"{sp}[{x / total:.10g}]" for sp, x in parts]
    backend = "HEOS"
    raw = str(fluid or "").strip()
    if "::" in raw:
        backend = raw.split("::", 1)[0].strip() or "HEOS"
    return f"{backend}::" + "&".join(normalized)


def resolve_coolprop_pair(
    *,
    temperature_c: Optional[float] = None,
    pressure_pa: Optional[float] = None,
    vapor_quality: Optional[float] = None,
    enthalpy_kj_kg: Optional[float] = None,
    entropy_kj_kg_k: Optional[float] = None,
    density_kg_m3: Optional[float] = None,
    err_cls: type[Exception],
) -> Tuple[str, float, str, float]:
    """Convert any valid 2-of-6 thermodynamic inputs into CoolProp SI pair arguments."""

    entries: list[Tuple[str, float]] = []
    if temperature_c is not None:
        tk = _finite_float(temperature_c, "temperature_c", err_cls) + 273.15
        if tk <= 0.0:
            raise err_cls(
                "invalid_value", "temperature_c must be above absolute zero", field="temperature_c"
            )
        entries.append(("T", tk))
    if pressure_pa is not None:
        entries.append(("P", _positive_float(pressure_pa, "pressure_pa", err_cls)))
    if vapor_quality is not None:
        q = _finite_float(vapor_quality, "vapor_quality", err_cls)
        if not 0.0 <= q <= 1.0:
            raise err_cls(
                "invalid_value", "vapor_quality must be between 0 and 1", field="vapor_quality"
            )
        entries.append(("Q", q))
    if enthalpy_kj_kg is not None:
        entries.append(("Hmass", _finite_float(enthalpy_kj_kg, "enthalpy_kj_kg", err_cls) * 1000.0))
    if entropy_kj_kg_k is not None:
        entries.append(
            ("Smass", _finite_float(entropy_kj_kg_k, "entropy_kj_kg_k", err_cls) * 1000.0)
        )
    if density_kg_m3 is not None:
        entries.append(("Dmass", _positive_float(density_kg_m3, "density_kg_m3", err_cls)))

    if len(entries) != 2:
        raise err_cls(
            "invalid_fluid_state",
            "fluid state requires exactly two of temperature_c, pressure_pa, vapor_quality, "
            "enthalpy_kj_kg, entropy_kj_kg_k, or density_kg_m3",
        )
    return (entries[0][0], entries[0][1], entries[1][0], entries[1][1])


def evaluate_coolprop_props(
    fluid_name: str,
    pair: Tuple[str, float, str, float],
    reference_temperature_c: float,
    reference_pressure_pa: float,
    err_cls: type[Exception],
) -> dict[str, Any]:
    """Query CoolProp for state enthalpy, entropy, T, P, density, vapor quality, and dead state."""

    try:
        import CoolProp  # type: ignore
        from CoolProp.CoolProp import PropsSI  # type: ignore
    except ImportError as exc:
        raise err_cls(
            "missing_optional_dependency",
            "fluid-state calculations require: pip install quantity-and-quality[fluids]",
            field="fluid",
        ) from exc

    t0_k = _finite_float(reference_temperature_c, "reference_temperature_c", err_cls) + 273.15
    if t0_k <= 0.0:
        raise err_cls(
            "invalid_value",
            "reference_temperature_c must be above absolute zero",
            field="reference_temperature_c",
        )
    p0_pa = _positive_float(reference_pressure_pa, "reference_pressure_pa", err_cls)

    def _query(
        target_fluid: str,
    ) -> tuple[float, float, float, float, float, Optional[float], float, float]:
        h_val = float(PropsSI("Hmass", *pair, target_fluid)) / 1000.0
        s_val = float(PropsSI("Smass", *pair, target_fluid)) / 1000.0
        t_val = float(PropsSI("T", *pair, target_fluid)) - 273.15
        p_val = float(PropsSI("P", *pair, target_fluid))
        d_val = float(PropsSI("Dmass", *pair, target_fluid))
        try:
            q_val = float(PropsSI("Q", *pair, target_fluid))
            vq: Optional[float] = q_val if 0.0 <= q_val <= 1.0 else None
        except Exception:
            vq = None
        h0_val = float(PropsSI("Hmass", "T", t0_k, "P", p0_pa, target_fluid)) / 1000.0
        s0_val = float(PropsSI("Smass", "T", t0_k, "P", p0_pa, target_fluid)) / 1000.0
        return h_val, s_val, t_val, p_val, d_val, vq, h0_val, s0_val

    try:
        enthalpy, entropy, temp_c, press_pa, density, vapor_q, h0, s0 = _query(fluid_name)
    except Exception as exc:
        if fluid_name.startswith("HEOS::") and "&" in fluid_name:
            pr_name = "PR::" + fluid_name.split("::", 1)[1]
            try:
                enthalpy, entropy, temp_c, press_pa, density, vapor_q, h0, s0 = _query(pr_name)
                fluid_name = pr_name
            except Exception:
                raise err_cls(
                    "invalid_fluid_state",
                    f"CoolProp could not evaluate the declared {fluid_name} state: {exc}",
                    field="fluid",
                ) from exc
        else:
            raise err_cls(
                "invalid_fluid_state",
                f"CoolProp could not evaluate the declared {fluid_name} state: {exc}",
                field="fluid",
            ) from exc

    return {
        "fluid": fluid_name,
        "enthalpy_kj_kg": enthalpy,
        "entropy_kj_kg_k": entropy,
        "temperature_c": temp_c,
        "pressure_pa": press_pa,
        "density_kg_m3": density,
        "vapor_quality": vapor_q,
        "reference_enthalpy_kj_kg": h0,
        "reference_entropy_kj_kg_k": s0,
        "reference_temperature_c": float(reference_temperature_c),
        "reference_pressure_pa": p0_pa,
        "property_backend": "CoolProp",
        "property_backend_version": str(CoolProp.__version__),
    }


def solve_component_outlet_state(
    fluid_name: str,
    inlet_props: Mapping[str, Any],
    *,
    outlet_pressure_pa: float,
    component_type: str,
    isentropic_efficiency: Optional[float],
    reference_temperature_c: float,
    reference_pressure_pa: float,
    err_cls: type[Exception],
) -> Tuple[dict[str, Any], dict[str, Any]]:
    """Compute actual outlet state for turbine/compressor/pump/valve/nozzle from inlet + P_out."""

    comp = str(component_type).strip().lower()
    if comp not in _COMPONENT_TYPES:
        raise err_cls(
            "unsupported_mode",
            f"component_type must be one of {sorted(_COMPONENT_TYPES)}",
            field="component_type",
        )
    p_out = _positive_float(outlet_pressure_pa, "outlet_pressure_pa", err_cls)
    h_in = float(inlet_props["enthalpy_kj_kg"])
    s_in = float(inlet_props["entropy_kj_kg_k"])

    if comp in {"valve", "throttle"}:
        out_props = evaluate_coolprop_props(
            fluid_name,
            ("P", p_out, "Hmass", h_in * 1000.0),
            reference_temperature_c,
            reference_pressure_pa,
            err_cls,
        )
        return out_props, {
            "component_type": comp,
            "isentropic_efficiency": None,
            "isentropic_outlet_enthalpy_kj_kg": None,
            "work_direction": "none_throttling",
        }

    eta_s = (
        1.0
        if isentropic_efficiency is None
        else _positive_float(isentropic_efficiency, "isentropic_efficiency", err_cls)
    )
    if eta_s > 1.0:
        raise err_cls(
            "invalid_value",
            "isentropic_efficiency must be in (0, 1]",
            field="isentropic_efficiency",
        )

    iso_props = evaluate_coolprop_props(
        fluid_name,
        ("P", p_out, "Smass", s_in * 1000.0),
        reference_temperature_c,
        reference_pressure_pa,
        err_cls,
    )
    h_s = float(iso_props["enthalpy_kj_kg"])
    if comp in {"turbine", "expander", "nozzle"}:
        h_out = h_in - eta_s * (h_in - h_s)
        direction = "output"
    else:
        h_out = h_in + (h_s - h_in) / eta_s
        direction = "input"

    out_props = evaluate_coolprop_props(
        fluid_name,
        ("P", p_out, "Hmass", h_out * 1000.0),
        reference_temperature_c,
        reference_pressure_pa,
        err_cls,
    )
    return out_props, {
        "component_type": comp,
        "isentropic_efficiency": eta_s,
        "isentropic_outlet_enthalpy_kj_kg": h_s,
        "work_direction": direction,
    }


def evaluate_humid_air_psychrometrics(
    temperature_c: float,
    pressure_pa: float,
    *,
    relative_humidity: Optional[float] = None,
    humidity_ratio: Optional[float] = None,
    wet_bulb_c: Optional[float] = None,
    dew_point_c: Optional[float] = None,
    err_cls: type[Exception],
) -> dict[str, Any]:
    """Evaluate complete CoolProp humid-air psychrometric state via HAPropsSI."""

    try:
        import CoolProp  # type: ignore
        from CoolProp.HumidAirProp import HAPropsSI  # type: ignore
    except ImportError as exc:
        raise err_cls(
            "missing_optional_dependency",
            "psychrometric calculations require: pip install quantity-and-quality[fluids]",
        ) from exc

    t_k = _finite_float(temperature_c, "temperature_c", err_cls) + 273.15
    if t_k <= 0.0:
        raise err_cls(
            "invalid_value", "temperature_c must be above absolute zero", field="temperature_c"
        )
    p_pa = _positive_float(pressure_pa, "pressure_pa", err_cls)

    moisture_specs = [
        ("R", relative_humidity, "relative_humidity"),
        ("W", humidity_ratio, "humidity_ratio"),
        ("Twb", wet_bulb_c, "wet_bulb_c"),
        ("Tdp", dew_point_c, "dew_point_c"),
    ]
    provided = [(k, v, fld) for k, v, fld in moisture_specs if v is not None]
    if len(provided) != 1:
        raise err_cls(
            "invalid_humid_air_state",
            "provide exactly one of relative_humidity, humidity_ratio, wet_bulb_c, or dew_point_c",
        )
    key, raw_val, fld = provided[0]
    val = _finite_float(raw_val, fld, err_cls)
    if key == "R" and not 0.0 <= val <= 1.0:
        raise err_cls(
            "invalid_value", "relative_humidity must be between 0 and 1", field="relative_humidity"
        )
    if key == "W" and val < 0.0:
        raise err_cls("invalid_value", "humidity_ratio must be nonnegative", field="humidity_ratio")
    if key in {"Twb", "Tdp"}:
        val += 273.15

    try:
        w = float(HAPropsSI("W", "T", t_k, "P", p_pa, key, val))
        rh = float(HAPropsSI("R", "T", t_k, "P", p_pa, key, val))
        twb_c = float(HAPropsSI("Twb", "T", t_k, "P", p_pa, key, val)) - 273.15
        tdp_c = float(HAPropsSI("Tdp", "T", t_k, "P", p_pa, key, val)) - 273.15
        h_kj_kg = float(HAPropsSI("Hha", "T", t_k, "P", p_pa, key, val)) / 1000.0
        v_m3_kg = float(HAPropsSI("Vha", "T", t_k, "P", p_pa, key, val))
    except Exception as exc:
        raise err_cls(
            "invalid_humid_air_state",
            f"CoolProp could not evaluate the declared humid-air state: {exc}",
        ) from exc

    return {
        "temperature_c": float(temperature_c),
        "pressure_pa": p_pa,
        "humidity_ratio": w,
        "relative_humidity": rh,
        "wet_bulb_c": twb_c,
        "dew_point_c": tdp_c,
        "enthalpy_kj_kg_da": h_kj_kg,
        "specific_volume_m3_kg_da": v_m3_kg,
        "property_backend": "CoolProp humid air",
        "property_backend_version": str(CoolProp.__version__),
    }
