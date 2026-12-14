"""Strict Chat Completions contract. Quotes are checked again against the actual listing."""
import os


def model():
    return os.environ.get("CHILD_FILTER_MODEL") or "gpt-6-luna"


def record(**fields):
    return dict(type="object", additionalProperties=False, required=list(fields), properties=fields)


def choices(*values):
    return dict(type="string", enum=list(values))


STRING = {"type": "string"}
INT = {"type": "integer"}
OPTIONAL = {"type": ["string", "null"]}
PROOF = record(age_months=INT, evidence_type=choices("explicit_age", "toddler_program", "preschool_program"),
               source_quote=STRING, activity_quote=STRING)
SCHEMA = record(
    is_cinema_screening={"type": "boolean"},
    suitable_ages_months=dict(type="array", items=INT),
    participation_access=choices("open_family_activity", "general_spectator",
                                 "restricted_school_or_competition", "adult_or_trade_event", "unknown"),
    child_evidence=dict(type="array", items=PROOF),
    locality=OPTIONAL, location_evidence=OPTIONAL, confidence={"type": "number"},
    reason=STRING, event_description=STRING,
    is_event={"type": "boolean"}, title=OPTIONAL, venue=OPTIONAL,
    day=OPTIONAL, day_quote=OPTIONAL, start=OPTIONAL, start_quote=OPTIONAL,
    end=OPTIONAL, end_quote=OPTIONAL, price=OPTIONAL, registration=OPTIONAL,
    availability=OPTIONAL, status=choices("closed", "open", "unknown"),
    setting=choices("indoor", "outdoor", "unknown"), series=OPTIONAL,
)
FORMAT = dict(type="json_schema", json_schema=dict(name="programme", strict=True, schema=SCHEMA))
