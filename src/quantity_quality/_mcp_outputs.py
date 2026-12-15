"""Stable core fields of the Physics MCP tool results; extra metadata is additive."""

from typing import Any

from .tiers import list_fidelity_tiers

NUMBER = {"type": "number"}
STRING = {"type": "string"}
OBJECT = {"type": "object"}
BOOL = {"type": "boolean"}
STRINGS = {"type": "array", "items": STRING}
TIER = {"enum": [definition.tier for definition in list_fidelity_tiers()]}


def obj(**fields: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": fields, "required": list(fields)}


def items(**fields: dict[str, Any]) -> dict[str, Any]:
    return obj(items={"type": "array", "items": obj(**fields)})


RECORD = obj(
    type={"enum": ["energy", "power"]},
    unit=STRING,
    exergy_factor={"type": ["number", "null"]},
    fidelity_tier=TIER,
    notation=STRING,
    assumptions=STRINGS,
    warnings=STRINGS,
)
RECORD["oneOf"] = [
    obj(type={"const": "energy"}, quantity=NUMBER, accessible_exergy={"type": ["number", "null"]}),
    obj(type={"const": "power"}, power=NUMBER, accessible_exergy_rate={"type": ["number", "null"]}),
]
REFERENCE_FIELDS = {"id": STRING, "name": STRING, "category": STRING}

OUTPUT_SCHEMAS = {
    "calculate_stream": RECORD,
    "report_energy": RECORD,
    "thermal_exergy": RECORD,
    "cooling_exergy": RECORD,
    "account_energy": obj(
        schema_version=STRING, complete=BOOL, missing=STRINGS, stages=OBJECT, warnings=STRINGS
    ),
    "capabilities": obj(schema_version=STRING, request_schema=STRING, stream_types=OBJECT),
    "assess_exergy_match": obj(
        source_fx=NUMBER,
        demand_fx=NUMBER,
        exergy_destroyed=NUMBER,
        unit=STRING,
        entropy_generated_mj_per_k=NUMBER,
        match_grade=STRING,
    ),
    "thermal_cascade_match": obj(
        source_temp_c=NUMBER,
        sink_c=NUMBER,
        unit=STRING,
        stages={"type": "array", "items": OBJECT},
        exergy_destruction_avoided=NUMBER,
    ),
    "minimum_separation_work": obj(minimum_separation_work_mwh_ex_per_t=NUMBER, unit=STRING),
    "circularity_exergy_advantage": obj(
        virgin_min_mwh_ex_per_t=NUMBER,
        secondary_min_mwh_ex_per_t=NUMBER,
        exergy_saved_mwh_ex_per_t=NUMBER,
        advantage_ratio=NUMBER,
        unit=STRING,
    ),
    "registry": items(suffix=STRING, family=STRING, meaning=STRING, required_metadata=STRINGS),
    "tiers": items(tier=TIER, name=STRING, summary=STRING, minimum_context=STRINGS),
    "reference_examples": items(**REFERENCE_FIELDS),
    "reference_example": obj(**REFERENCE_FIELDS),
}
