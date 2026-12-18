"""Local Model Context Protocol server for Quantity + Quality.

The server calls the installed deterministic library directly over MCP stdio.
It does not call the hosted HTTP API and therefore needs no API key, account,
or network connection. Its wire contract is identical in an isolated install
and in a workspace containing the other Exergy Lab packages.
"""

from __future__ import annotations

import argparse
from typing import Any, Optional, Sequence

from . import __version__
from ._mcp_fallback import Server
from ._mcp_outputs import OUTPUT_SCHEMAS
from .accounting import account_energy_chain
from .api import cooling as _cooling
from .api import report as _report
from .api import thermal as _thermal
from .matching import assess_exergy_match as _assess_exergy_match
from .matching import circularity_exergy_advantage as _circularity_exergy_advantage
from .matching import minimum_separation_work_detail as _minimum_separation_work_detail
from .matching import thermal_cascade_match as _thermal_cascade_match
from .reference import filter_reference_examples, get_reference_example
from .registry import registry_as_dict
from .schema import load_stream_request_schema
from .streams import calculate_stream as _calculate_stream
from .streams import stream_capabilities as _stream_capabilities
from .tiers import tiers_as_dict


def _stream_tool_input_schema() -> dict[str, Any]:
    canonical = load_stream_request_schema()
    fields = (
        "stream_type",
        "quantity",
        "unit",
        "output_unit",
        "mass",
        "mass_unit",
        "fluid",
        "mixture_components",
        "temperature_c",
        "pressure_pa",
        "vapor_quality",
        "enthalpy_kj_kg",
        "entropy_kj_kg_k",
        "density_kg_m3",
        "inlet_temperature_c",
        "inlet_pressure_pa",
        "inlet_vapor_quality",
        "inlet_enthalpy_kj_kg",
        "inlet_entropy_kj_kg_k",
        "outlet_temperature_c",
        "outlet_pressure_pa",
        "outlet_vapor_quality",
        "outlet_enthalpy_kj_kg",
        "outlet_entropy_kj_kg_k",
        "component_type",
        "isentropic_efficiency",
        "allow_work_input",
        "reference_temperature_c",
        "reference_pressure_pa",
        "reported_energy_basis",
    )
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["request"],
        "properties": {
            "request": {
                "type": "object",
                "properties": {field: canonical["properties"][field] for field in fields},
                "description": "Use flat, stream-specific fields; see capabilities for other inputs.",
            },
        },
    }


def create_mcp_server(
    *,
    streamable_http_path: str = "/mcp",
    stateless_http: bool = False,
    host: str = "127.0.0.1",
) -> Server:
    """Build the MCP server and register the public, keyless calculation tools."""

    # The HTTP options stay accepted so
    # existing host configuration keeps importing and constructing the server.
    _ = streamable_http_path, stateless_http, host
    server = Server(
        "Quantity and Quality",
        version=__version__,
        instructions=(
            "Calculate energy quantity, Exergy Factor, accessible exergy, and "
            "Applied Exergy. This local server calls the deterministic Python "
            "library directly; no API key or network access is used."
        ),
    )

    def tool(handler, **metadata):
        return server.tool(
            handler,
            output_schema=OUTPUT_SCHEMAS[handler.__name__],
            annotations={
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            **metadata,
        )

    def calculate_stream(request: dict[str, Any]) -> dict[str, Any]:
        return _calculate_stream(request).as_dict()

    tool(
        calculate_stream,
        input_schema=_stream_tool_input_schema(),
        description=(
            "Calculate energy and accessible exergy for a physical stream. For steam "
            "condensing or changing state, set request.stream_type='fluid', fluid='Water', "
            "mass in kg, and flat inlet_* and outlet_* state fields. For saturated states, "
            "give each state's absolute pressure in Pa (1 bar = 100000 Pa) and vapor quality "
            "(1 for saturated vapor, 0 for saturated liquid), not a nested state object. "
            "Set reported_energy_basis='enthalpy_change' for heat released, output_unit='kWh' "
            "for kWh, and reference_temperature_c for the environment."
        ),
    )

    @tool
    def account_energy(request: dict[str, Any]) -> dict[str, Any]:
        """Account primary/secondary/final/useful energy and Applied Exergy."""

        return account_energy_chain(request).as_dict()

    @tool
    def report_energy(
        quantity: float,
        unit: str,
        exergy_factor: float,
        reference: str = "",
        boundary: str = "",
        basis: str = "",
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        """Create a quantity-plus-quality record from a supplied Exergy Factor."""

        return _report(
            quantity,
            unit,
            fx=exergy_factor,
            reference=reference,
            boundary=boundary,
            basis=basis,
            label=label,
        ).as_dict()

    @tool
    def thermal_exergy(
        quantity: float,
        source_c: float,
        sink_c: Optional[float] = None,
        unit: str = "MWh_th",
        return_c: Optional[float] = None,
    ) -> dict[str, Any]:
        """Calculate thermal Exergy Factor (isothermal Carnot, or sensible log-mean with return_c)."""

        return _thermal(
            quantity=quantity,
            unit=unit,
            source_c=source_c,
            sink_c=sink_c,
            return_c=return_c,
        ).as_dict()

    @tool
    def cooling_exergy(
        quantity: float,
        cold_service_c: float,
        ambient_sink_c: float,
        unit: str = "MWh_cooling",
        return_c: Optional[float] = None,
    ) -> dict[str, Any]:
        """Calculate cooling-service Exergy Factor below ambient (or sensible chilled loop with return_c)."""

        return _cooling(
            quantity=quantity,
            unit=unit,
            cold_service_c=cold_service_c,
            ambient_sink_c=ambient_sink_c,
            return_c=return_c,
        ).as_dict()

    @tool
    def capabilities() -> dict[str, Any]:
        """List supported stream types and their calculation capabilities."""

        return _stream_capabilities()

    @tool
    def assess_exergy_match(
        source_fx: float,
        demand_fx: float,
        demand_energy: float = 1.0,
        first_law_efficiency: float = 1.0,
        cop: Optional[float] = None,
        sink_c: float = 20.0,
        unit: str = "MWh",
    ) -> dict[str, Any]:
        """Match source quality to demand quality and report exergy destruction."""

        return _assess_exergy_match(
            source_fx,
            demand_fx,
            demand_energy=demand_energy,
            first_law_efficiency=first_law_efficiency,
            cop=cop,
            sink_c=sink_c,
            unit=unit,
        ).as_dict()

    @tool
    def thermal_cascade_match(
        source_temp_c: float,
        demands: list[list[float]],
        sink_c: float = 20.0,
        unit: str = "MWh",
    ) -> dict[str, Any]:
        """Compare cascaded versus direct heating of ordered thermal demands."""

        return _thermal_cascade_match(
            source_temp_c,
            [(float(temperature_c), float(energy)) for temperature_c, energy in demands],
            sink_c=sink_c,
            unit=unit,
        ).as_dict()

    @tool
    def minimum_separation_work(
        target_mole_fraction: Optional[float] = None,
        molar_mass_g_per_mol: float = 63.546,
        recovery_fraction: float = 1.0,
        sink_c: float = 20.0,
        target_mass_fraction: Optional[float] = None,
        matrix_molar_mass_g_per_mol: Optional[float] = None,
        feed_mole_fractions: Optional[list[float]] = None,
        full_separation: bool = False,
        activity_coefficient: float = 1.0,
        second_law_efficiency: Optional[float] = None,
    ) -> dict[str, Any]:
        """Reversible minimum separation work in MWh_ex/t (supports mole%, wt%, multi-species, gamma, eta_II)."""

        return _minimum_separation_work_detail(
            target_mole_fraction,
            molar_mass_g_per_mol=molar_mass_g_per_mol,
            recovery_fraction=recovery_fraction,
            sink_c=sink_c,
            target_mass_fraction=target_mass_fraction,
            matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
            feed_mole_fractions=feed_mole_fractions,
            full_separation=full_separation,
            activity_coefficient=activity_coefficient,
            second_law_efficiency=second_law_efficiency,
        )

    @tool
    def circularity_exergy_advantage(
        virgin_mole_fraction: Optional[float] = None,
        secondary_mole_fraction: Optional[float] = None,
        molar_mass_g_per_mol: float = 63.546,
        reduction_gibbs_mj_per_kg: float = 0.0,
        secondary_needs_reduction: bool = False,
        sink_c: float = 20.0,
        virgin_mass_fraction: Optional[float] = None,
        secondary_mass_fraction: Optional[float] = None,
        matrix_molar_mass_g_per_mol: Optional[float] = None,
        second_law_efficiency: Optional[float] = None,
    ) -> dict[str, Any]:
        """Compare minimum exergy for virgin ore versus secondary feedstock recovery (mole% or wt%)."""

        return _circularity_exergy_advantage(
            virgin_mole_fraction,
            secondary_mole_fraction,
            molar_mass_g_per_mol=molar_mass_g_per_mol,
            reduction_gibbs_mj_per_kg=reduction_gibbs_mj_per_kg,
            secondary_needs_reduction=secondary_needs_reduction,
            sink_c=sink_c,
            virgin_mass_fraction=virgin_mass_fraction,
            secondary_mass_fraction=secondary_mass_fraction,
            matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
            second_law_efficiency=second_law_efficiency,
        ).as_dict()

    @tool
    def registry() -> list[dict[str, Any]]:
        """List the typed carrier suffix registry."""

        return registry_as_dict()

    @tool
    def tiers() -> list[dict[str, Any]]:
        """List Exergy Factor fidelity tiers."""

        return tiers_as_dict()

    @tool
    def reference_examples(
        category: Optional[str] = None,
        text: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Find bundled reference examples by category or text."""

        return filter_reference_examples(category=category, text=text)

    @tool
    def reference_example(reference_id: str) -> dict[str, Any]:
        """Return one bundled reference example by stable identifier."""

        return get_reference_example(reference_id)

    return server


def run_mcp_server(transport: str = "stdio") -> int:
    """Run the local MCP server over stdio."""

    return create_mcp_server().run(transport=transport)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for the standalone ``quantity-quality-mcp`` script."""

    parser = argparse.ArgumentParser(
        prog="quantity-quality-mcp",
        description="Serve Quantity and Quality calculation tools over MCP stdio.",
    )
    parser.add_argument("--transport", choices=("stdio",), default="stdio")
    args = parser.parse_args(argv)
    return run_mcp_server(transport=args.transport)


if __name__ == "__main__":  # pragma: no cover - exercised by an MCP host
    raise SystemExit(main())
