"""Require the approved canonical source and a separate distribution record."""
import json
from pathlib import Path
from release_source import APPROVED_PACKAGE, PIN, verify_pin

root = Path(__file__).resolve().parents[1]
decision = json.loads((root / "hosted/release-approval.json").read_text())
verify_pin((root / PIN).read_bytes(), decision["approved_public_package_commit"])
record = decision.get("distribution_review_record")
if not isinstance(record, str) or not record.strip():
    raise SystemExit("BLOCKED: whole-image distribution approval required for this exact pin.")
print("PASS source and distribution decisions for", APPROVED_PACKAGE)
