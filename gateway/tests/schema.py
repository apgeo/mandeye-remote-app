"""Checks data against api/openapi.yaml."""
import pathlib

import yaml
from jsonschema import Draft202012Validator

SPEC = yaml.safe_load((pathlib.Path(__file__).parents[2] / "api/openapi.yaml").read_text())


def check(name, data):
    schema = {"$ref": f"#/components/schemas/{name}", "components": SPEC["components"]}
    errors = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in Draft202012Validator(schema).iter_errors(data)]
    extra = set(data) - set(SPEC["components"]["schemas"][name]["properties"])
    assert not errors and not extra, (name, errors, extra)
