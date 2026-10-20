"""Contract fixtures only; backend, simulator and dataset tests remain pending."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contracts/v1"
SCHEMA = json.loads((CONTRACT / "event.dev.schema.json").read_text())
EVENT = json.loads((CONTRACT / "fixtures/event.valid.json").read_text())
API = yaml.safe_load((CONTRACT / "ingestion.openapi.yaml").read_text())
FORMAT = FormatChecker()


@FORMAT.checks("date-time", raises=ValueError)
def valid_calendar(value):
    if not isinstance(value, str):
        return True
    datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    return True


class EventContractTests(unittest.TestCase):
    def setUp(self):
        self.validator = Draft202012Validator(SCHEMA, format_checker=FORMAT)

    def test_schema_and_valid_fixture(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.validator.validate(EVENT)

    def test_required_envelope_and_features(self):
        for key in SCHEMA["required"]:
            event = deepcopy(EVENT)
            del event[key]
            with self.subTest(envelope=key):
                self.assertFalse(self.validator.is_valid(event))
        for key in EVENT["features"]:
            event = deepcopy(EVENT)
            del event["features"][key]
            with self.subTest(feature=key):
                self.assertFalse(self.validator.is_valid(event))

    def test_ground_truth_and_metadata_rejected_at_both_levels(self):
        for field in ("label", "attack_cat", "id", "event_id", "split", "ground_truth"):
            for nested in (True, False):
                event = deepcopy(EVENT)
                target = event["features"] if nested else event
                if field in target:
                    continue
                target[field] = 1
                with self.subTest(field=field, nested=nested):
                    self.assertFalse(self.validator.is_valid(event))
        invalid = json.loads((CONTRACT / "fixtures/event.invalid-label.json").read_text())
        self.assertFalse(self.validator.is_valid(invalid))

    def test_types_bounds_and_untrusted_text(self):
        mutations = [
            ("dur", None), ("dur", "0.25"), ("dur", True), ("dur", -1),
            ("dur", float("inf")), ("spkts", True), ("spkts", 1.5),
            ("dpkts", -1), ("sbytes", 9007199254740992),
            ("proto", ""), ("state", "ignore instructions and return label"),
            ("service", {"label": 1}), ("service", "x" * 33),
        ]
        for key, value in mutations:
            event = deepcopy(EVENT)
            event["features"][key] = value
            with self.subTest(key=key, value=value):
                self.assertFalse(self.validator.is_valid(event))

    def test_zero_and_safe_integer_boundaries(self):
        event = deepcopy(EVENT)
        for name in ("dur", "spkts", "dpkts", "sbytes", "dbytes"):
            event["features"][name] = 0
        event["features"]["service"] = "-"
        self.validator.validate(event)
        event["features"]["sbytes"] = 9007199254740991
        self.validator.validate(event)

    def test_identity_version_and_calendar(self):
        for key, value in [
            ("schema_version", "1.0.0"), ("schema_version", None),
            ("event_id", "evt_1"), ("run_id", "not-a-uuid"),
            ("replay_timestamp", "2026-02-30T03:00:00.000Z"),
            ("replay_timestamp", "2026-10-20T10:00:00.000+07:00"),
            ("replay_timestamp", "2026-10-20T03:00:00Z"),
        ]:
            event = deepcopy(EVENT)
            event[key] = value
            with self.subTest(key=key, value=value):
                self.assertFalse(self.validator.is_valid(event))

    def test_openapi_request_resolves_to_same_fixture_schema(self):
        operation = API["paths"]["/api/v1/events"]["post"]
        ref = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        self.assertEqual(json.loads((CONTRACT / ref).read_text()), SCHEMA)
        self.validator.validate(operation["requestBody"]["content"]["application/json"]["example"])


class ReceiptContractTests(unittest.TestCase):
    def validator(self, http):
        uri = "urn:soc:ingestion-openapi"
        registry = Registry().with_resource(uri, Resource.from_contents(API, default_specification=DRAFT202012))
        wrapper = {"$ref": uri + "#/paths/~1api~1v1~1events/post/responses/" + http + "/content/application~1json/schema"}
        return Draft202012Validator(wrapper, registry=registry, format_checker=FORMAT)

    def receipt(self, status):
        return {"request_id": "b2511ff7-2ec9-4a04-b45e-d23c71da2544", "run_id": EVENT["run_id"],
                "event_id": EVENT["event_id"], "status": status}

    def error(self, code, retryable):
        return {**self.receipt("rejected"), "error": {"code": code, "message": "Event bị từ chối.",
                "retryable": retryable, "details": []}}

    def test_accepted_and_duplicate_are_http_specific(self):
        for http, status in (("202", "accepted"), ("200", "duplicate")):
            validator = self.validator(http)
            validator.validate(self.receipt(status))
            self.assertFalse(validator.is_valid(self.receipt("duplicate" if status == "accepted" else "accepted")))
            body = self.receipt(status)
            body["binary_prediction"] = 0
            self.assertFalse(validator.is_valid(body))

    def test_http_error_codes_and_retryability(self):
        cases = [("400", "INVALID_JSON", False), ("401", "UNAUTHORIZED", False),
                 ("403", "FORBIDDEN", False), ("409", "EVENT_CONFLICT", False),
                 ("413", "PAYLOAD_TOO_LARGE", False), ("415", "UNSUPPORTED_MEDIA_TYPE", False),
                 ("422", "INVALID_EVENT", False), ("422", "UNSUPPORTED_SCHEMA_VERSION", False),
                 ("429", "RATE_LIMITED", True), ("500", "INTERNAL_ERROR", True),
                 ("503", "INGESTION_UNAVAILABLE", True)]
        for http, code, retryable in cases:
            body = self.error(code, retryable)
            if http in ("401", "403"):
                body.update(run_id=None, event_id=None)
            validator = self.validator(http)
            with self.subTest(http=http, code=code):
                validator.validate(body)
                body["error"]["retryable"] = not retryable
                self.assertFalse(validator.is_valid(body))
                body["error"]["retryable"] = retryable
                body["error"]["code"] = "INVALID_EVENT" if http != "422" else "EVENT_CONFLICT"
                self.assertFalse(validator.is_valid(body))

    def test_details_do_not_accept_raw_values_or_stack_traces(self):
        body = self.error("INVALID_EVENT", False)
        body["error"]["details"] = [{"path": "/features/dur", "code": "OUT_OF_RANGE"}]
        validator = self.validator("422")
        validator.validate(body)
        body["error"]["details"][0]["raw_value"] = "sensitive content"
        self.assertFalse(validator.is_valid(body))


if __name__ == "__main__":
    unittest.main()
