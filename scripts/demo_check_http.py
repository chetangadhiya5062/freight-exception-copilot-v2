"""HTTP half of scripts/demo_check.sh (M17.1). Standard library only.

    python3 -I scripts/demo_check_http.py API_URL UI_URL [--after-restart]

Checks the UI page, the queue through the API and through the UI proxy, then approves and
executes every action of DEMO-0001 through the API and expects state RESOLVED. With
--after-restart (after a second `up --force-recreate`) it only checks that the queue holds exactly
the five DEMO cases, DEMO-0001 still RESOLVED: the seed neither failed nor duplicated nor reset."""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

CASE = "DEMO-0001"
EXPECT_STATES = {
    "DEMO-0001": "AWAITING_APPROVAL",
    "DEMO-0002": "AWAITING_APPROVAL",
    "DEMO-0003": "AWAITING_APPROVAL",
    "DEMO-0004": "AWAITING_APPROVAL",
    "DEMO-0005": "WAITING_DOCS",
}
LICENCE = "DEMO-LICENCE-0001"  # a clearly named demo value; the API only requires it to be present


def call(method: str, url: str, body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def get_json(url: str):
    status, text = call("GET", url)
    if status != 200:
        raise SystemExit(f"FAIL GET {url} -> {status}: {text[:200]}")
    return json.loads(text)


def check(cond: bool, ok: str, fail: str) -> None:
    if not cond:
        raise SystemExit(f"FAIL {fail}")
    print(f"ok   {ok}")


def queue_states(base: str) -> dict[str, str]:
    return {c["case_ref"]: c["state"] for c in get_json(f"{base}/cases")}


def main() -> None:
    api, ui = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")
    actions = "--after-restart" not in sys.argv

    if actions:
        status, page = call("GET", ui + "/")
        check(status == 200 and 'id="root"' in page, "UI page served (id=root)", f"UI {status}")
        before = queue_states(api)
        check(
            before == EXPECT_STATES, f"API queue has the 5 DEMO cases {before}", f"queue {before}"
        )
        via_ui = queue_states(f"{ui}/api")
        check(via_ui == before, "UI proxy /api/cases returns the same queue", f"proxy {via_ui}")
    else:
        now = queue_states(api)
        want = {**EXPECT_STATES, CASE: "RESOLVED"}
        check(
            now == want,
            "queue is still exactly the 5 DEMO cases, DEMO-0001 RESOLVED",
            f"queue {now}",
        )
        return

    prop = get_json(f"{api}/cases/{CASE}/proposal")
    acts = prop["actions"]
    check(len(acts) > 0, f"{CASE} proposes {len(acts)} actions", "no actions proposed")
    for a in acts:
        body = {
            "action_index": a["index"],
            "approver": "demo-check",
            "role": a["required_role"],
            "decision": "approve",
            "payload_hash": a["payload_hash"],
        }
        if a["risk"] == "regulated_write":
            body["licence_id"] = LICENCE
        status, text = call("POST", f"{api}/cases/{CASE}/approvals", body)
        check(
            status == 201,
            f"approved action {a['index']} ({a['action_type']})",
            f"approve {status}: {text[:200]}",
        )
    for a in acts:
        key = f"demo-check-{CASE}-{a['index']}"
        body = {"action_index": a["index"], "payload_hash": a["payload_hash"]}
        status, text = call(
            "POST", f"{api}/cases/{CASE}/executions", body, {"Idempotency-Key": key}
        )
        check(status == 201, f"executed action {a['index']}", f"execute {status}: {text[:200]}")

    deadline = time.monotonic() + 30
    state = ""
    while time.monotonic() < deadline:
        state = get_json(f"{api}/cases/{CASE}/status")["state"]
        if state == "RESOLVED":
            break
        time.sleep(1)
    check(state == "RESOLVED", f"{CASE} reached RESOLVED", f"{CASE} is {state}")
    via_ui = get_json(f"{ui}/api/cases/{CASE}/status")
    check(
        via_ui["state"] == "RESOLVED" and via_ui["finished"],
        "UI proxy shows RESOLVED",
        f"proxy {via_ui}",
    )


if __name__ == "__main__":
    main()
