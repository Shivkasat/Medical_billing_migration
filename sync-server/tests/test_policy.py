"""Sync policy (D9 defaults, decision D: owner-only admin API in S5b)."""
from __future__ import annotations

from sync_server.catalog import EVENT_TYPES, GROUPS, LEDGER, MASTER


def test_the_default_policy_is_the_d9_list_and_the_catalogue_is_consistent():
    assert sorted(g for g, c in GROUPS.items() if c == LEDGER) == ["expenses", "purchase_returns", "purchases", "sales", "stock_adjustments", "stock_transfers"]
    assert sorted(g for g, c in GROUPS.items() if c == MASTER) == sorted(["products", "product_batches", "product_categories", "customers", "customer_contacts", "doctors",
                                                                      "manufacturers", "suppliers", "branches", "shop_settings"])          # the 10 synced-master of D9
    assert all(EVENT_TYPES[t][0] in GROUPS for t in EVENT_TYPES) and len(EVENT_TYPES) == len(set(EVENT_TYPES))
    assert not [t for t in EVENT_TYPES if t.split(".")[0] in ("draft_bill", "branch_stock", "tenant_user", "role", "reminder")]            # no local-only table has an event


def test_a_new_store_syncs_everything_by_default(env):
    a = env.device()
    pol = env.client.get("/v1/policy", headers=a.headers).json()
    assert pol["policy_version"] == 1 and all(v["enabled"] for v in pol["entities"].values()) and set(pol["entities"]) == set(GROUPS)
    assert pol["entities"]["sales"]["category"] == LEDGER and pol["entities"]["products"]["category"] == MASTER
    results = a.push([a.event(t, {"x": 1}) for t in sorted(EVENT_TYPES) if t != "stock.adjusted"]).json()
    assert results["rejected"] == 0, [r for r in results["results"] if r["status"] == "rejected"]                     # every catalogued event type is accepted


def test_a_disabled_entity_is_rejected_with_a_clear_code_and_the_rest_of_the_batch_goes_on(env):
    a = env.device()
    r = env.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"expenses": False}}, headers=env.ops())
    assert r.status_code == 200 and r.json()["policy_version"] == 2 and r.json()["entities"]["expenses"]["enabled"] is False
    batch = [a.event("sale.created"), a.event("expense.created"), a.event("product.upserted"), a.event("expense.voided"), a.event("sale.payment_added")]
    res = a.push(batch).json()
    assert [x["status"] for x in res["results"]] == ["accepted", "rejected", "accepted", "rejected", "accepted"]
    assert res["results"][1]["code"] == "category_disabled" and res["results"][1]["details"] == {"entity_group": "expenses"} and "expenses" in res["results"][1]["message"]
    assert [x.get("seq") for x in res["results"] if x["status"] == "accepted"] == [1, 2, 3]                            # rejected ones cost no seq
    assert env.client.get("/v1/policy", headers=a.headers).json()["entities"]["expenses"]["enabled"] is False        # devices can read the policy and stop emitting it
    assert env.client.post("/v1/devices/heartbeat", json={}, headers=a.headers).json()["policy_version"] == 2


def test_a_whole_category_can_be_switched_off_then_one_entity_back_on(env):
    a = env.device()
    r = env.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"categories": {"synced-master": False}, "entities": {"products": True}}, headers=env.ops())
    ent = r.json()["entities"]
    assert ent["products"]["enabled"] is True and ent["customers"]["enabled"] is False and ent["sales"]["enabled"] is True
    res = a.push([a.event("customer.upserted"), a.event("product.upserted"), a.event("sale.created")]).json()
    assert [x.get("code") or x["status"] for x in res["results"]] == ["category_disabled", "accepted", "accepted"]


def test_switching_a_group_back_on_accepts_it_again_and_changes_are_per_store(env):
    a, other = env.device("CL-AAAA0001"), env.device("CL-BBBB0002")
    env.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"sales": False}}, headers=env.ops())
    assert a.push([a.event("sale.created")]).json()["rejected"] == 1
    assert other.push([other.event("sale.created")]).json()["accepted"] == 1                                              # store B never saw the change
    env.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"sales": True}}, headers=env.ops())
    assert a.push([a.event("sale.created")]).json()["accepted"] == 1


def test_an_event_that_was_already_accepted_is_still_acknowledged_after_the_policy_changes(env):
    a = env.device()
    e = a.event("sale.created")
    assert a.push([e]).json()["accepted"] == 1
    env.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"sales": False}}, headers=env.ops())
    assert a.push([e]).json()["results"][0]["status"] == "duplicate"                  # so the device can drop it from its outbox instead of retrying for ever


def test_policy_input_is_validated_and_only_the_owner_may_change_it(env_sqlite):
    e = env_sqlite
    a = e.device()
    bad = e.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"draft_bills": True}}, headers=e.ops())
    assert bad.status_code == 422 and "draft_bills" in bad.text and "sales" in bad.text
    assert e.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"categories": {"local-only": True}}, headers=e.ops()).status_code == 422
    assert e.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"sales": False}}, headers=e.ops("licence-service")).status_code == 403
    assert e.client.put(f"/v1/ops/tenants/{a.tenant}/policy", json={"entities": {"sales": False}}, headers=a.headers).status_code == 401
    assert e.client.get(f"/v1/ops/tenants/{a.tenant}/policy", headers=e.ops("licence-service")).status_code == 403
    assert e.client.get("/v1/policy", headers=a.headers).json()["entities"]["sales"]["enabled"] is True                 # nothing changed
    assert e.client.put("/v1/ops/tenants/bad%20id/policy", json={}, headers=e.ops()).status_code == 422


def test_policy_set_before_the_first_device_registers_still_applies(env):
    env.client.put("/v1/ops/tenants/CL-AAAA0001/policy", json={"categories": {"synced-ledger": False}}, headers=env.ops())
    a = env.device("CL-AAAA0001")
    assert a.push([a.event("sale.created"), a.event("product.upserted")]).json()["results"][0]["code"] == "category_disabled"
