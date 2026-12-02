"""Shared fakes for the control-center tests."""

from __future__ import annotations

import json
import subprocess
from typing import Any


class FakeRunner:
    """Answers the gh calls the app and the doctor make, recording every write."""

    def __init__(
        self,
        secrets: list[str] | None = None,
        variables: dict[str, str] | None = None,
        labels: list[dict[str, str]] | None = None,
        policies: list[dict] | None = None,
        rulesets: list[dict] | None = None,
    ) -> None:
        self.secrets = list(secrets or [])
        self.variables = dict(variables or {})
        self.labels = list(labels or [])
        self.policies = list(policies or [])
        self.rulesets = list(rulesets or [])
        self.calls: list[dict[str, Any]] = []

    def writes(self, kind: str, target: str | None = None) -> list[list[str]]:
        return [
            call["args"]
            for call in self.calls
            if kind in call["args"] and (target is None or target in call["args"])
        ]

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        self.calls.append({"args": args, "stdin": kwargs.get("input")})
        out = "[]"
        if "secret" in args and "list" in args:
            out = json.dumps([{"name": n, "updatedAt": "now"} for n in self.secrets])
        elif "variable" in args and "list" in args:
            out = json.dumps(
                [{"name": n, "value": v, "updatedAt": "now"} for n, v in self.variables.items()]
            )
        elif "label" in args and "list" in args:
            out = json.dumps(self.labels)
        elif "api" in args and "user" in args:
            out = json.dumps({"login": "operator"})
        elif "api" in args and any("actions/policies" in str(a) for a in args):
            if any(str(a).split("?")[0].endswith("/actions/policies") for a in args):
                out = json.dumps({"policies": self.policies})
            else:
                out = json.dumps(self.policies[0] if self.policies else {})
        elif "api" in args and any(str(a).endswith("/rulesets") for a in args):
            out = json.dumps(self.rulesets)
        elif "api" in args and "/rulesets/" in str(args[-1]):
            out = json.dumps(self.rulesets[0] if self.rulesets else {})
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")
