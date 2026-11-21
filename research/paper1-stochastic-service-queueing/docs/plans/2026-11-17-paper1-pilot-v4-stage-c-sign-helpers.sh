# Signing helpers of the stage-C sheet. They only rewrite a request the harness produced;
# they never compute or change a manifest digest, and they refuse to overwrite a signed file.
p1_sign_auth() {  # p1_sign_auth <request.json> <signed.json> "<who authorises>"
  python3 - "$1" "$2" "$3" <<'P'
import json, os, sys
req_path, out_path, who = sys.argv[1:4]
req = json.load(open(req_path, encoding="utf-8"))
assert req.get("schema_version") == "paper1-nvidia-authorization-request-v1", req.get("schema_version")
assert req.get("request_status") == "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED", req.get("request_status")
assert who.strip(), "name of the person who authorises is empty"
assert not os.path.lexists(out_path), f"refusing to overwrite {out_path}"
signed = dict(req)
signed["schema_version"] = signed.pop("target_schema_version")
signed["request_status"] = "HUMAN_APPROVED"
signed["authorized_by"] = who.strip()
with open(out_path, "x", encoding="utf-8") as fh:
    fh.write(json.dumps(signed, indent=2, sort_keys=True) + "\n")
print(json.dumps({k: signed[k] for k in ("campaign_id", "stage_scope", "manifest_sha256", "max_seconds", "max_usd", "hourly_rate_usd", "authorized_by") if k in signed}, indent=2))
P
}
p1_sign_approvals() {  # p1_sign_approvals <approvals.request.json> <signed.json> "<researcher>" "<supervisor>"
  python3 - "$1" "$2" "$3" "$4" <<'P'
import json, os, sys
req_path, out_path, researcher, supervisor = sys.argv[1:5]
req = json.load(open(req_path, encoding="utf-8"))
assert req.get("schema_version") == "paper1-nvidia-approvals-request-v1", req.get("schema_version")
assert req.get("request_status") == "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED", req.get("request_status")
assert researcher.strip() and supervisor.strip(), "both approval statements are required"
assert not os.path.lexists(out_path), f"refusing to overwrite {out_path}"
signed = dict(req)
signed["schema_version"] = signed.pop("target_schema_version")
signed["request_status"] = "HUMAN_APPROVED"
signed["researcher_approval"] = researcher.strip()
signed["supervisor_approval"] = supervisor.strip()
with open(out_path, "x", encoding="utf-8") as fh:
    fh.write(json.dumps(signed, indent=2, sort_keys=True) + "\n")
print(json.dumps({k: signed[k] for k in ("campaign_id", "manifest_sha256", "max_seconds", "max_usd", "hourly_rate_usd", "researcher_approval", "supervisor_approval") if k in signed}, indent=2))
P
}
