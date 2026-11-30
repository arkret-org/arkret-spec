"""Execute the recipient queue's ordered transition transcripts on symbolic signed objects."""

import json

from .core import ARTIFACTS, Lint, load_json


VECTOR = "ak.vector.mls.welcome_recipient_delivery_queue.v1"
FIXTURE = ARTIFACTS / "fixtures/mls-welcome-recipient-delivery-queue-fixture.json"
SCENARIOS = {
    "human_mixed_pages", "parallel_response_loss", "terminal_and_late_replica",
    "agent_policy_and_controller", "agent_endpoint_replacement", "capacity_and_replay",
    "realm_order_and_missing_material", "human_generation_and_revocation",
    "bound_welcome_survives_expiry_offline_restart",
}
TERMINAL = {"delivered", "invalidated"}


class Queue:
    def __init__(self, case, objects):
        self.objects = objects
        self.profile = case["recipient"]
        self.capacity = case["capacity"]
        self.rows = {}
        self.realm = {}
        self.pages = {}
        self.consumed = {}
        self.auth = "current"
        self.endpoint_active = True
        self.frontier = 0
        self.last_position = 0
        self.online = True

    def cut(self, realm):
        return self.realm.setdefault(realm, {
            "generation": 1, "joined": True, "binding": True,
            "anchored": True, "allowed": True, "revision": 0,
        })

    def occupancy(self):
        return sum(row["state"] not in TERMINAL for row in self.rows.values())

    def gate(self, row):
        if row["kind"] == "device_message":
            return "queued"
        if row["binding"] != self.auth:
            return "invalidated"
        cut = self.cut(row["realm"])
        if (not cut["joined"] or not cut["binding"] or row["generation"] != cut["generation"]
                or row.get("controller_generation", 1) != cut.get("controller_generation", 1)):
            return "invalidated"
        if not (cut["anchored"] and row["material"] and cut["allowed"]):
            return "deferred"
        return "queued"

    def reconcile(self):
        blocked = set()
        last_in_realm = {}
        for row in self.rows.values():  # Immutable insertion order within each Realm.
            if row["state"] in TERMINAL:
                continue
            state = self.gate(row)
            if row["kind"] == "mls_welcome":
                if state == "queued" and row["realm"] in blocked:
                    state = "deferred"
                if state == "deferred":
                    blocked.add(row["realm"])
            if state == "queued" and row["kind"] == "mls_welcome":
                previous = last_in_realm.get(row["realm"], 0)
                if row["position"] <= previous or (row["state"] == "deferred" and row["position"] <= self.frontier):
                    self.last_position += 1
                    row["position"] = self.last_position
                last_in_realm[row["realm"]] = row["position"]
            row["state"] = state

    def enqueue(self, source, names):
        pending = {}
        for name in names:
            obj = self.objects[name]
            if obj["kind"] not in {"mls_welcome", "device_message"}:
                return "wrong_branch"
            key = obj["identity"]
            previous = self.rows.get(key) or pending.get(key)
            if previous and previous["object"] != name:
                return "duplicate_conflict"
            if not previous:
                pending[key] = dict(obj, object=name, state="queued", material=True)
        if not pending:
            return "duplicate"
        if source != "replica" and self.occupancy() + len(pending) > self.capacity:
            return "quota_exceeded"
        for key, row in pending.items():
            self.last_position += 1
            row["position"] = self.last_position
            self.rows[key] = row
        self.reconcile()
        return "accepted"

    def read(self, surface, binding, after, limit, page):
        if not self.endpoint_active or binding != self.auth or (surface == "subscribe" and self.profile != "human"):
            return "denied"
        parent = self.pages[after] if after else None
        if parent and parent["binding"] != binding:
            return "denied"
        start = parent["end"] if parent else 0
        rows = sorted(self.rows.values(), key=lambda row: row["position"])
        visible = [r for r in rows if r["position"] > start and r["state"] == "queued"
                   and r["binding"] == binding]
        batch = visible[:limit]
        if batch:
            end = batch[-1]["position"]
            self.frontier = max(self.frontier, end)
            identities = [r["identity"] for r in batch]
            self.pages[page] = {
                "end": end, "binding": binding,
                "covered": sorted(set((parent["covered"] if parent else []) + identities)),
            }
        return {"objects": [r["object"] for r in batch], "more": len(batch) < len(visible)}

    def acknowledge(self, page, binding, durable):
        token = self.pages.get(page)
        if not self.endpoint_active or not token or binding != self.auth or token["binding"] != binding:
            return "invalid_ack_token"
        if not set(token["covered"]).issubset(durable):
            return "client_withholds_ack"
        count = 0
        for key in token["covered"]:
            if self.rows[key]["state"] not in TERMINAL:
                self.rows[key]["state"] = "delivered"
                count += 1
        return count

    def change(self, realm, fact):
        cut = self.cut(realm)
        if fact in {"leave_with_leaf", "ban_with_leaf"}:
            if cut["joined"]:
                cut["revision"] += 1
            cut["joined"] = False
        elif fact == "new_join":
            cut["generation"] += 1
            cut["joined"] = True
        else:
            field, value = {
                "controller_left": ("binding", False), "controller_joined": ("binding", True),
                "unanchored": ("anchored", False), "anchored": ("anchored", True),
                "policy_deny": ("allowed", False), "policy_allow": ("allowed", True),
            }[fact]
            cut[field] = value
            if fact == "controller_joined":
                cut["controller_generation"] = cut.get("controller_generation", 1) + 1
        self.reconcile()
        return cut["revision"]

    def step(self, action, args):
        if action == "enqueue":
            return self.enqueue(*args)
        if action == "read":
            return self.read(*args)
        if action == "ack":
            return self.acknowledge(*args)
        if action == "change":
            return self.change(*args)
        if action == "inspect":
            return {"states": {k: r["state"] for k, r in self.rows.items()}, "capacity_used": self.occupancy()}
        if action == "material":
            key, available = args
            self.rows[key]["material"] = available
            self.reconcile()
            return self.rows[key]["state"]
        if action == "replace_endpoint":
            self.auth, = args
            self.endpoint_active = True
            self.reconcile()
            return self.occupancy()
        if action == "endpoint_active":
            self.endpoint_active, = args
            return self.occupancy()
        if action == "restart":
            # Reconstruct the durable cut, including issued snapshots and their exception sets.
            self.__dict__ = json.loads(json.dumps(vars(self)))
            self.reconcile()
            return self.occupancy()
        if action == "disconnect_governor":
            self.online = False
            return self.occupancy()
        if action == "content_expiry":
            return self.occupancy()
        if action == "consume":
            key, binding, receipt = args
            row = self.rows[key]
            if (self.auth != binding or row["binding"] != binding or not self.endpoint_active
                    or row["kind"] != "mls_welcome" or receipt != row["object"]):
                return "receipt_rejected"
            if key not in self.consumed:
                self.consumed[key] = {"receipt": receipt, "objects": []}
            return self.consumed[key]
        raise ValueError(f"unknown queue action {action}")


def check_welcome_delivery_queue(lint: Lint):
    data = load_json(lint, FIXTURE)
    if not isinstance(data, dict):
        lint.fail(FIXTURE, "queue fixture must be an object")
        return
    cases = data.get("cases", [])
    names = [c["name"] for c in cases]
    if data.get("covers_vectors") != [VECTOR] or sorted(names) != sorted(SCENARIOS):
        lint.fail(FIXTURE, "missing or duplicate recipient queue scenario or vector binding")
    for case in cases:
        if not case.get("steps"):
            lint.fail(FIXTURE, f"{case['name']}: missing transition transcript")
            continue
        queue = Queue(case, data["objects"])
        for index, step in enumerate(case["steps"], 1):
            try:
                actual = queue.step(step["action"], step["args"])
                if actual != step["expect"]:
                    raise ValueError(f"expected {step['expect']!r}, got {actual!r}")
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                lint.fail(FIXTURE, f"{case['name']} step {index} ({step['action']}): {exc}")
                break
