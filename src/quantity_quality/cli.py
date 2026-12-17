from __future__ import annotations

import argparse
import json
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Iterable, Optional

from .accounting import EnergyAccountingError, account_energy_chain
from .adoption import (
    ADOPTION_FIELDS,
    COMMON_NOTATION_EXAMPLES,
    INPUT_PATTERNS,
    STANDARD_INTEGRATION_POINTS,
)
from .api import (
    electricity as build_electricity,
)
from .api import (
    from_notation as build_from_notation,
)
from .api import (
    fuel as build_fuel,
)
from .api import (
    lookup as build_lookup,
)
from .api import (
    report as build_report,
)
from .api import (
    solar as build_solar,
)
from .api import (
    thermal as build_thermal,
)
from .clean import clean_file
from .core import solar_exergy_rate, verify_notation
from .matching import assess_exergy_match
from .records import REPORT_SCHEMA_VERSION
from .reference import filter_reference_examples
from .registry import registry_as_dict
from .scenario import compare_scenario_file, scenario_to_markdown, scenario_to_table
from .schema import (
    load_energy_accounting_request_schema,
    load_record_schema,
    load_stream_request_schema,
)
from .streams import StreamCalculationError, calculate_stream, stream_capabilities
from .tiers import tiers_as_dict
from .web_export import write_web_data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quantity-quality",
        description=(
            "Calculate energy quantity, Exergy Factor, accessible exergy, and optional "
            "end-use Applied Exergy accounts."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_package_version()}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    report = subparsers.add_parser(
        "report", help="Create one short-form report: 1 MWh_th, fx = 0.730."
    )
    report.add_argument("--quantity", type=float, required=True)
    report.add_argument("--unit", required=True)
    report.add_argument("--fx", "--exergy-factor", dest="exergy_factor", type=float, required=True)
    _add_context_args(report)
    report.add_argument("--label", default="")
    report.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    report.set_defaults(func=cmd_report)

    parse = subparsers.add_parser("parse", help="Parse notation like '1 MWh_e, fx = 1.0'.")
    parse.add_argument("notation")
    parse.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    parse.set_defaults(func=cmd_parse)

    thermal = subparsers.add_parser("thermal", help="Compute a thermal Exergy Factor.")
    thermal.add_argument("--source-c", type=float, required=True)
    thermal.add_argument(
        "--sink-c", type=float, default=None, help="Reference sink in C; defaults to 20 C."
    )
    thermal.add_argument("--quantity", type=float, default=1.0)
    thermal.add_argument("--unit", default="MWh_th")
    _add_context_args(thermal)
    thermal.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    thermal.set_defaults(func=cmd_thermal)

    solar = subparsers.add_parser(
        "solar", help="Compute solar radiation fx and optional exergy rate."
    )
    solar.add_argument("--quantity", type=float, default=1.0)
    solar.add_argument("--unit", default="MWh_solar")
    solar.add_argument("--reference-c", type=float, default=20.0)
    solar.add_argument("--irradiance-w-m2", type=float, default=None)
    solar.add_argument("--area-m2", type=float, default=None)
    _add_context_args(
        solar, reference="20 C reference environment", boundary="solar resource boundary"
    )
    solar.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    solar.set_defaults(func=cmd_solar)

    calc = subparsers.add_parser("calc", help="Calculate common Quantity + Quality records.")
    calc_subparsers = calc.add_subparsers(dest="calc_command", required=True)

    calc_custom = calc_subparsers.add_parser(
        "custom", help="Calculate from quantity, unit, and fx."
    )
    calc_custom.add_argument("--quantity", type=float, required=True)
    calc_custom.add_argument("--unit", required=True)
    calc_custom.add_argument(
        "--fx", "--exergy-factor", dest="exergy_factor", type=float, required=True
    )
    _add_context_args(calc_custom)
    calc_custom.add_argument("--label", default="")
    calc_custom.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_custom.set_defaults(func=cmd_report)

    calc_thermal = calc_subparsers.add_parser("thermal", help="Calculate thermal Exergy Factor.")
    calc_thermal.add_argument("--source-c", type=float, required=True)
    calc_thermal.add_argument(
        "--sink-c", type=float, default=None, help="Reference sink in C; defaults to 20 C."
    )
    calc_thermal.add_argument("--quantity", type=float, default=1.0)
    calc_thermal.add_argument("--unit", default="MWh_th")
    _add_context_args(calc_thermal)
    calc_thermal.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_thermal.set_defaults(func=cmd_thermal)

    calc_cooling = calc_subparsers.add_parser(
        "cooling", help="Calculate cooling service Exergy Factor."
    )
    calc_cooling.add_argument("--cold-service-c", type=float, required=True)
    calc_cooling.add_argument("--ambient-sink-c", type=float, required=True)
    calc_cooling.add_argument("--quantity", type=float, default=1.0)
    calc_cooling.add_argument("--unit", default="MWh_cooling")
    calc_cooling.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_cooling.set_defaults(func=cmd_calc_cooling)

    calc_electricity = calc_subparsers.add_parser(
        "electricity", help="Calculate delivered electricity at fx = 1."
    )
    calc_electricity.add_argument("--quantity", type=float, default=1.0)
    calc_electricity.add_argument("--unit", default="MWh")
    calc_electricity.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_electricity.set_defaults(func=cmd_calc_electricity)

    calc_fuel = calc_subparsers.add_parser("fuel", help="Calculate a bundled fuel preset.")
    calc_fuel.add_argument("--fuel", required=True)
    calc_fuel.add_argument("--basis", default="HHV")
    calc_fuel.add_argument("--quantity", type=float, default=1.0)
    calc_fuel.add_argument("--unit", default="")
    calc_fuel.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_fuel.set_defaults(func=cmd_calc_fuel)

    calc_reference = calc_subparsers.add_parser(
        "reference", help="Calculate from a bundled reference id."
    )
    calc_reference.add_argument("id")
    calc_reference.add_argument("--quantity", type=float, default=1.0)
    calc_reference.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    calc_reference.set_defaults(func=cmd_lookup)

    lookup = subparsers.add_parser("lookup", help="Show one reference example.")
    lookup.add_argument("id")
    lookup.add_argument("--quantity", type=float, default=1.0)
    lookup.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    lookup.set_defaults(func=cmd_lookup)

    list_cmd = subparsers.add_parser("list", help="List bundled reference examples.")
    list_cmd.add_argument("--category")
    list_cmd.add_argument("--text")
    list_cmd.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    list_cmd.set_defaults(func=cmd_list)

    examples = subparsers.add_parser("examples", help="Show common industry notation examples.")
    examples.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    examples.set_defaults(func=cmd_examples)

    registry = subparsers.add_parser("registry", help="Show core carrier registry suffixes.")
    registry.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    registry.set_defaults(func=cmd_registry)

    tiers = subparsers.add_parser("tiers", help="Show Fidelity Tier definitions.")
    tiers.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    tiers.set_defaults(func=cmd_tiers)

    verify = subparsers.add_parser(
        "verify",
        help="Re-derive the Exergy Factor a record states, from its own declaration bracket.",
    )
    verify.add_argument(
        "notation", help='For example: "1 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]"'
    )
    verify.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    verify.set_defaults(func=cmd_verify)

    annotate = subparsers.add_parser(
        "annotate", help="Clean messy energy records into Quantity + Quality records."
    )
    _add_clean_args(annotate)
    annotate.set_defaults(func=cmd_annotate)

    clean = subparsers.add_parser("clean", help="Alias for annotate: clean messy energy records.")
    _add_clean_args(clean)
    clean.set_defaults(func=cmd_annotate)

    compare_cmd = subparsers.add_parser("compare", help="Compare a scenario JSON/YAML file.")
    compare_cmd.add_argument("scenario", help="Scenario .json, .yaml, or .yml file")
    compare_cmd.add_argument("--format", choices=("table", "json", "markdown"), default="table")
    compare_cmd.add_argument(
        "--output", "-o", default="", help="Optional output file for JSON or Markdown."
    )
    compare_cmd.set_defaults(func=cmd_compare)

    validate = subparsers.add_parser("validate", help="Validate/preview messy energy records.")
    validate.add_argument("input", help="Input .csv, .json, .jsonl, .ndjson, .xlsx, or .xls file")
    validate.add_argument(
        "--mapping",
        default="",
        help="JSON object or path mapping standard fields to source fields.",
    )
    validate.add_argument(
        "--defaults", default="", help="JSON object or path with default field values."
    )
    validate.add_argument("--default-sink-c", type=float, default=20.0)
    validate.add_argument(
        "--no-default-sink",
        action="store_true",
        help="Do not assume T0 = 20 C for thermal records.",
    )
    validate.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    validate.set_defaults(func=cmd_validate)

    schema = subparsers.add_parser("schema", help="Show the minimum adoption fields.")
    schema.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    schema.add_argument("--json-schema", action="store_true", help="Emit the record JSON Schema.")
    schema.set_defaults(func=cmd_schema)

    calculate = subparsers.add_parser(
        "calculate",
        help="Calculate Q, fx, and accessible exergy from one JSON stream request.",
    )
    calculate.add_argument("request", help="Inline JSON object or path to a JSON request file.")
    calculate.add_argument("--json", action="store_true", help="Emit the full JSON result.")
    calculate.set_defaults(func=cmd_calculate_stream)

    capabilities = subparsers.add_parser(
        "capabilities", help="Show the stream request shapes supported by this version."
    )
    capabilities.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    capabilities.add_argument(
        "--json-schema", action="store_true", help="Emit the stream request JSON Schema."
    )
    capabilities.set_defaults(func=cmd_capabilities)

    account = subparsers.add_parser(
        "account",
        help=("Account for primary, secondary, final, useful energy, Applied Exergy, and service."),
    )
    account.add_argument(
        "request",
        nargs="?",
        help="Inline JSON object or path to an end-use accounting request.",
    )
    account.add_argument("--json", action="store_true", help="Emit the full JSON result.")
    account.add_argument(
        "--json-schema", action="store_true", help="Emit the accounting request JSON Schema."
    )
    account.set_defaults(func=cmd_account)

    match = subparsers.add_parser(
        "match",
        help="Match source quality to demand quality and account for the exergy destroyed.",
    )
    match.add_argument("--source-fx", type=float, required=True)
    match.add_argument("--demand-fx", type=float, required=True)
    match.add_argument("--energy", type=float, default=1.0, help="Demand energy delivered.")
    match.add_argument("--eff", type=float, default=1.0, help="First-law efficiency in (0, 1].")
    match.add_argument(
        "--cop",
        type=float,
        default=None,
        help="Coefficient of performance for a heat pump or chiller; replaces --eff.",
    )
    match.add_argument("--sink-c", type=float, default=20.0)
    match.add_argument("--unit", default="MWh")
    match.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    match.set_defaults(func=cmd_match)

    export_web = subparsers.add_parser(
        "export-web-data", help="Export static website reference data."
    )
    export_web.add_argument(
        "--output", "-o", required=True, help="Output JSON file for website reference data."
    )
    export_web.add_argument(
        "--js-output",
        default="",
        help="Optional synchronous browser data bundle loaded before script.js.",
    )
    export_web.add_argument(
        "--contract-output",
        default="",
        help="Optional copy of the versioned cross-product conformance contract.",
    )
    export_web.set_defaults(func=cmd_export_web_data)

    serve_api = subparsers.add_parser(
        "serve-api", help="Run the deterministic Quantity + Quality HTTP API."
    )
    serve_api.add_argument("--host", default="127.0.0.1")
    serve_api.add_argument("--port", type=int, default=8000)
    serve_api.add_argument(
        "--reload", action="store_true", help="Reload on code changes during local development."
    )
    serve_api.set_defaults(func=cmd_serve_api)

    mcp_server = subparsers.add_parser(
        "mcp-server",
        aliases=("mcp",),
        help="Run the local keyless Model Context Protocol server.",
    )
    mcp_server.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport; stdio is the default for agent integrations.",
    )
    mcp_server.set_defaults(func=cmd_mcp_server)

    return parser


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args) or 0)
    except ValueError as exc:
        if not isinstance(exc, (StreamCalculationError, EnergyAccountingError)):
            exc = _cli_input_error(exc)
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": exc.as_dict()}), file=sys.stderr)
        else:
            print(f"error [{exc.code}]: {exc}", file=sys.stderr)
        return 2


def _cli_input_error(exc: ValueError) -> StreamCalculationError:
    message = str(exc)
    if message == "source temperature must be greater than or equal to sink temperature":
        return StreamCalculationError("invalid_input", message, field="source_c")
    if message.startswith("quantity must be"):
        return StreamCalculationError("invalid_input", message, field="quantity")
    if message.startswith("unknown fuel/basis preset:"):
        return StreamCalculationError("invalid_input", message, field="fuel")
    if message.startswith("expected notation like"):
        return StreamCalculationError("invalid_input", message, field="notation")
    return StreamCalculationError("invalid_input", message)


def cmd_report(args: argparse.Namespace) -> int:
    record = build_report(
        args.quantity,
        args.unit,
        fx=args.exergy_factor,
        label=args.label or None,
        reference=args.reference,
        boundary=args.boundary,
        basis=args.operating_basis,
    )
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_parse(args: argparse.Namespace) -> int:
    record = build_from_notation(args.notation)
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_thermal(args: argparse.Namespace) -> int:
    record = build_thermal(
        quantity=args.quantity,
        unit=args.unit,
        source_c=args.source_c,
        sink_c=args.sink_c,
        reference=args.reference,
        boundary=args.boundary or "thermal stream",
        basis=args.operating_basis,
    )
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_solar(args: argparse.Namespace) -> int:
    reference_k = args.reference_c + 273.15
    report = build_solar(
        quantity=args.quantity,
        unit=args.unit,
        reference_c=args.reference_c,
        reference=args.reference,
        boundary=args.boundary or "solar resource boundary",
        basis=args.operating_basis,
    ).as_dict()
    if args.irradiance_w_m2 is not None and args.area_m2 is not None:
        report["solar_exergy_rate_w"] = solar_exergy_rate(
            args.irradiance_w_m2,
            args.area_m2,
            reference_k,
        )
    _emit_report(report, args.json)
    return 0


def cmd_calc_cooling(args: argparse.Namespace) -> int:
    record = calculate_stream(
        {
            "stream_type": "cooling",
            "quantity": args.quantity,
            "unit": args.unit,
            "cold_service_c": args.cold_service_c,
            "ambient_sink_c": args.ambient_sink_c,
        }
    )
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_calc_electricity(args: argparse.Namespace) -> int:
    record = build_electricity(quantity=args.quantity, unit=args.unit)
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_calc_fuel(args: argparse.Namespace) -> int:
    record = build_fuel(
        args.quantity,
        args.fuel,
        basis=args.basis,
        unit=args.unit or None,
    )
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_lookup(args: argparse.Namespace) -> int:
    record = build_lookup(args.id, quantity=args.quantity)
    payload = record.as_dict()
    if args.json:
        _emit_json(payload)
    else:
        print(payload.get("label", args.id))
        print(f"report: {payload['full_notation']}")
        print(
            f"accessible exergy: {payload['accessible_exergy']:.6g} {payload['accessible_exergy_unit']}"
        )
        capabilities = ", ".join(payload.get("capabilities", []))
        if capabilities:
            print(f"capabilities: {capabilities}")
        missing = ", ".join(payload.get("missing_context", []))
        if missing:
            print(f"missing context: {missing}")
        print(f"reference: {payload['reference']}")
        print(f"basis: {payload['basis']}")
        adoption_note = payload.get("metadata", {}).get("adoption_note", "")
        if adoption_note:
            print(f"use: {adoption_note}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    records = filter_reference_examples(category=args.category, text=args.text)
    if args.json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "records": records})
    else:
        for record in records:
            print(f"{record['id']}: {record['name']} | fx={record['exergy_factor']}")
    return 0


def cmd_examples(args: argparse.Namespace) -> int:
    if args.json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "records": COMMON_NOTATION_EXAMPLES})
    else:
        for record in COMMON_NOTATION_EXAMPLES:
            notation = record.get("full_notation") or record["notation"]
            print(f"{notation:64}  {record['name']}  ({record['where_used']})")
    return 0


def cmd_registry(args: argparse.Namespace) -> int:
    records = registry_as_dict()
    if args.json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "records": records})
    else:
        for record in records:
            examples = ", ".join(record.get("examples", []))
            print(f"{record['suffix']:16} {record['meaning']} ({record['family']})")
            if examples:
                print(f"{'':16} examples: {examples}")
    return 0


def cmd_tiers(args: argparse.Namespace) -> int:
    records = tiers_as_dict()
    if args.json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "records": records})
    else:
        for record in records:
            print(f"{record['tier']} {record['name']}: {record['summary']}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Check a published record against its own declaration.

    Exits non-zero when a verifiable record disagrees with its bracket, so this
    can gate a pipeline: a report whose stated factors no longer match the
    temperatures beside them fails the build rather than being published.

    A record with no bracket exits 0 with a note. It has not been contradicted —
    there is nothing to check it against — and failing on it would punish the
    short form the framework explicitly permits.
    """

    check = verify_notation(args.notation)
    if args.json:
        _emit_json(
            {
                "schema_version": REPORT_SCHEMA_VERSION,
                "notation": args.notation,
                "verifiable": check.verifiable,
                "agrees": check.agrees,
                "stated_exergy_factor": check.stated_exergy_factor,
                "recomputed_exergy_factor": check.recomputed_exergy_factor,
                "equation": check.equation,
                "substitution": check.substitution,
                "difference": check.difference,
                "tolerance": check.tolerance,
                "reason": check.reason,
            }
        )
    else:
        print(args.notation)
        print(f"  {check}")
        if check.verifiable and not check.agrees:
            print(
                f"  stated {check.stated_exergy_factor} but the declared temperatures give "
                f"{check.recomputed_exergy_factor:.5f} (off by {check.difference:.5f}, "
                f"tolerance {check.tolerance})"
            )
    return 1 if (check.verifiable and not check.agrees) else 0


def cmd_annotate(args: argparse.Namespace) -> int:
    summary = clean_file(
        args.input,
        output=args.output or None,
        mapping=_load_json_arg(args.mapping),
        defaults=_load_json_arg(args.defaults),
        assume_default_sink=not args.no_default_sink,
        default_sink_c=args.default_sink_c,
        detailed=getattr(args, "detailed", False),
    )
    if args.json:
        _emit_json(summary)
    else:
        print(f"records: {summary['clean_records']} clean / {summary['total_records']} total")
        print(f"needs attention: {summary['records_needing_attention']}")
        if args.output:
            print(f"wrote: {args.output}")
        # Say which assumptions were made, not only what is missing. A screening
        # default that nobody sees is the thing that ends up in a published report.
        presumed = [
            assumption
            for record in summary.get("records", [])
            for assumption in (record.get("assumptions") or [])
            if "presumptive" in str(assumption)
        ]
        if presumed:
            print(f"\nassumed for {len(presumed)} row(s) — confirm before reporting:")
            for assumption in sorted(set(presumed)):
                print(f"  - {assumption}")
        if summary["issues"]:
            print("\nstill needs a number from you:")
            for issue in summary["issues"]:
                print(f"  row {issue['row']}: {issue['field']} - {issue['message']}")
    return 0 if summary["ok"] else 2


def cmd_validate(args: argparse.Namespace) -> int:
    summary = clean_file(
        args.input,
        mapping=_load_json_arg(args.mapping),
        defaults=_load_json_arg(args.defaults),
        assume_default_sink=not args.no_default_sink,
        default_sink_c=args.default_sink_c,
    )
    if args.json:
        _emit_json(summary)
    else:
        print(f"valid: {summary['ok']}")
        print(f"records: {summary['clean_records']} clean / {summary['total_records']} total")
        print(f"needs attention: {summary['records_needing_attention']}")
        for issue in summary["issues"]:
            print(f"row {issue['row']}: {issue['field']} - {issue['message']}")
    return 0 if summary["ok"] else 2


def cmd_compare(args: argparse.Namespace) -> int:
    result = compare_scenario_file(args.scenario)
    if args.format == "json":
        text = json.dumps(result, indent=2) + "\n"
    elif args.format == "markdown":
        text = scenario_to_markdown(result)
    else:
        text = scenario_to_table(result) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote: {args.output}")
    else:
        print(text, end="")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    if args.json_schema:
        _emit_json(load_record_schema())
        return 0
    payload = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "recommended_fields": ADOPTION_FIELDS,
        "input_patterns": INPUT_PATTERNS,
        "integration_points": STANDARD_INTEGRATION_POINTS,
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"schema: {REPORT_SCHEMA_VERSION}")
        print("input patterns:")
        for name, fields in INPUT_PATTERNS.items():
            print(f"  - {name}: {', '.join(fields)}")
        print("recommended interoperable fields:")
        for field in ADOPTION_FIELDS:
            print(f"  - {field}")
        print("integration points:")
        for point in STANDARD_INTEGRATION_POINTS:
            print(f"  - {point['standard']}: {point['adoption_path']}")
    return 0


def cmd_calculate_stream(args: argparse.Namespace) -> int:
    record = calculate_stream(_load_request_arg(args.request))
    _emit_report(record.as_dict(), args.json)
    return 0


def cmd_capabilities(args: argparse.Namespace) -> int:
    if args.json_schema:
        _emit_json(load_stream_request_schema())
        return 0
    payload = stream_capabilities()
    if args.json:
        _emit_json(payload)
        return 0
    print(payload["purpose"])
    print("stream types:")
    for stream_type in payload["stream_types"]:
        print(f"  - {stream_type}")
    print("Use `quantity-quality capabilities --json` for request fields and examples.")
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    if args.json_schema:
        _emit_json(load_energy_accounting_request_schema())
        return 0
    if not args.request:
        raise EnergyAccountingError(
            "missing_input",
            "request is required unless --json-schema is used",
            field="request",
        )
    result = account_energy_chain(_load_request_arg(args.request)).as_dict()
    if args.json:
        _emit_json(result)
        return 0
    print(result.get("label", "End-use energy account"))
    for name, stage in result["stages"].items():
        line = f"{name}: {stage['quantity']:.6g} {stage['unit']}"
        if stage.get("fx") is None:
            line += f", fx = not supplied ({stage['accounting_method']})"
        else:
            line += f", fx = {stage['fx']:.3f}, X = {stage['exergy_mwh']:.6g} MWh_ex"
        print(line)
    if result.get("applied_exergy") is None:
        print("Applied Exergy: not available from the supplied stages")
    else:
        print(f"Applied Exergy: {result['applied_exergy']:.6g} {result['applied_exergy_unit']}")
    if result.get("service"):
        service = result["service"]
        print(f"Energy service: {service['quantity']:.6g} {service['unit']} ({service['name']})")
    return 0


def cmd_match(args: argparse.Namespace) -> int:
    result = assess_exergy_match(
        args.source_fx,
        args.demand_fx,
        demand_energy=args.energy,
        first_law_efficiency=args.eff,
        cop=args.cop,
        sink_c=args.sink_c,
        unit=args.unit,
    )
    payload = result.as_dict()
    if args.json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "match": payload})
        return 0
    print(f"match: source fx = {payload['source_fx']:.3f}, demand fx = {payload['demand_fx']:.3f}")
    print(f"grade: {payload['match_grade']}")
    print(f"source energy: {payload['source_energy']:.6g} {payload['unit']}")
    print(f"demand energy: {payload['demand_energy']:.6g} {payload['unit']}")
    print(f"source exergy: {payload['source_exergy']:.6g} MWh_ex")
    print(f"demand exergy: {payload['demand_exergy']:.6g} MWh_ex")
    print(f"exergy destroyed: {payload['exergy_destroyed']:.6g} MWh_ex")
    print(f"entropy generated: {payload['entropy_generated_mj_per_k']:.6g} MJ/K")
    print(f"matching efficiency: {payload['matching_efficiency']:.4f}")
    print(f"recommendation: {payload['recommendation']}")
    return 0


def cmd_export_web_data(args: argparse.Namespace) -> int:
    payload = write_web_data(
        args.output,
        js_output=args.js_output or None,
        conformance_output=args.contract_output or None,
    )
    print(f"wrote: {args.output}")
    if args.js_output:
        print(f"wrote: {args.js_output}")
    if args.contract_output:
        print(f"wrote: {args.contract_output}")
    print(f"schema: {payload['schema_version']}")
    print(f"presets: {len(payload['presets'])}")
    return 0


def cmd_serve_api(args: argparse.Namespace) -> int:
    try:
        import uvicorn  # type: ignore
    except ImportError as exc:
        raise SystemExit("API server requires: pip install quantity-and-quality[api]") from exc
    uvicorn.run(
        "quantity_quality.api_server:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def cmd_mcp_server(args: argparse.Namespace) -> int:
    try:
        from .mcp_server import run_mcp_server
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    run_mcp_server(transport=args.transport)
    return 0


def _add_context_args(
    parser: argparse.ArgumentParser,
    *,
    reference: str = "",
    boundary: str = "",
) -> None:
    parser.add_argument("--reference", default=reference)
    parser.add_argument("--boundary", default=boundary)
    parser.add_argument("--operating-basis", default="")


def _add_clean_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("input", help="Input .csv, .json, .jsonl, .ndjson, .xlsx, or .xls file")
    parser.add_argument(
        "--output", "-o", default="", help="Optional output .csv, .json, .jsonl, or .ndjson file"
    )
    parser.add_argument(
        "--mapping",
        default="",
        help="JSON object or path mapping standard fields to source fields.",
    )
    parser.add_argument(
        "--defaults", default="", help="JSON object or path with default field values."
    )
    parser.add_argument("--default-sink-c", type=float, default=20.0)
    parser.add_argument(
        "--no-default-sink",
        action="store_true",
        help="Do not assume T0 = 20 C for thermal records.",
    )
    parser.add_argument(
        "--detailed",
        action="store_true",
        help="Write every computed column. The default keeps your original columns plus the essential few.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON summary instead of text.")


def _emit_report(payload: dict, as_json: bool) -> None:
    if as_json:
        _emit_json({"schema_version": REPORT_SCHEMA_VERSION, "record": payload})
        return
    print(payload.get("label") or "energy report")
    print(f"report: {payload.get('full_notation') or payload['notation']}")
    exergy = payload.get("accessible_exergy", payload.get("accessible_exergy_rate"))
    exergy_unit = payload.get("accessible_exergy_unit", payload.get("accessible_exergy_rate_unit"))
    print(f"accessible exergy: {exergy:.6g} {exergy_unit}")
    capabilities = ", ".join(payload.get("capabilities", []))
    if capabilities:
        print(f"capabilities: {capabilities}")
    missing = ", ".join(payload.get("missing_context", []))
    if missing:
        print(f"missing context: {missing}")
    for assumption in payload.get("assumptions", []):
        print(f"assumption: {assumption}")
    for warning in payload.get("warnings", []):
        print(f"warning: {warning}")
    if "solar_exergy_rate_w" in payload:
        print(f"solar exergy rate: {payload['solar_exergy_rate_w']:.6g} W_ex")


def _emit_json(payload: object) -> None:
    print(json.dumps(payload, indent=2))


def _load_json_arg(value: str) -> Optional[dict]:
    if not value:
        return None
    path = Path(value)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = json.loads(value)
    if not isinstance(data, dict):
        raise ValueError("mapping/defaults must be a JSON object")
    return data


def _load_request_arg(value: str) -> dict:
    try:
        path = Path(value)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = json.loads(value)
    except json.JSONDecodeError as exc:
        raise StreamCalculationError("invalid_json", "stream request must be valid JSON") from exc
    if not isinstance(data, dict):
        raise StreamCalculationError("invalid_request", "stream request must be a JSON object")
    return data


def _package_version() -> str:
    try:
        return version("quantity-and-quality")
    except PackageNotFoundError:
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if pyproject.exists():
            match = re.search(
                r'^version = "([^"]+)"', pyproject.read_text(encoding="utf-8"), flags=re.MULTILINE
            )
            if match:
                return match.group(1)
        return "0.0.0+local"
