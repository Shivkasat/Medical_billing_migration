def test_pull_byte_budget_keeps_cursor_progress(env_sqlite):
    env = env_sqlite
    sender, receiver = env.device(), env.device()
    events = [sender.event("sale.created", {"invoice_no": f"INV-{i}", "notes": "x" * 230000}) for i in range(24)]
    for offset in range(0, len(events), 8):
        response = sender.push(events[offset:offset + 8])
        assert response.status_code == 200
        assert response.json()["accepted"] == 8
    page = receiver.pull()
    assert page.status_code == 200
    result = page.json()
    assert 0 < len(result["events"]) < 24
    assert result["has_more"] is True
    assert result["next_cursor"] == result["events"][-1]["seq"]
    assert len(page.content) <= 4 * 1024 * 1024 + 4096
    remaining, cursor = receiver.pull_all(after=result["next_cursor"])
    assert len(result["events"]) + len(remaining) == 24
    assert cursor == 24


def test_invalid_bearer_is_refused_before_json_parse(env_sqlite):
    for path in ("/v1/devices/register", "/v1/devices/heartbeat", "/v1/events/push", "/v1/conflicts"):
        result = env_sqlite.client.post(path, headers={"Authorization": "Bearer invalid", "Content-Type": "application/json"}, content=b"invalid-json")
        assert result.status_code == 401
