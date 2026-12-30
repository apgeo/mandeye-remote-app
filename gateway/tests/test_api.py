import unittest

from openapi_spec_validator import validate

from mandeye_gateway import API_VERSION, health, states
from schema import SPEC, check


class Api(unittest.TestCase):
    def test_file_is_valid(self):
        validate(SPEC)
        self.assertEqual(SPEC["info"]["version"], API_VERSION)

    def test_examples_match_their_schema(self):
        for name, example in SPEC["components"]["examples"].items():
            check({"info": "Info", "surveys": "SurveyList"}.get(name, "Status"), example["value"])
        for example in SPEC["components"]["responses"]["CommandResult"]["content"]["application/json"]["examples"].values():
            check("CommandResult", example["value"])

    def test_every_state_and_alert_is_known_on_both_sides(self):
        schemas = SPEC["components"]["schemas"]
        self.assertEqual(set(states.STATES.values()) | {"offline", "waking"}, set(schemas["State"]["enum"]))
        self.assertEqual(set(health.MESSAGES), set(schemas["AlertCode"]["enum"]))
        shown = {e["value"]["state"] for n, e in SPEC["components"]["examples"].items() if n not in ("info", "surveys")}
        self.assertEqual(shown, set(schemas["State"]["enum"]))
