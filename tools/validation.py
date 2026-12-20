"""Shared decoded JSON convention, applied independently by adapter and dispatcher."""
from jsonschema import Draft202012Validator, validators
from referencing import Registry

StrictValidator = validators.extend(
    # JSON Schema normally accepts 1.0 as an integer. Restrict only that type
    # so number and explicit alternatives keep their own semantics.
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int
    ),
)


def validator_for(schema):
    """Build a validator with an isolated schema registry for each validation boundary."""
    Draft202012Validator.check_schema(schema)
    return StrictValidator(schema, registry=Registry())
