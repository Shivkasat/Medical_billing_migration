"""Scanner websocket authentication must finish before joining the broker."""
import pytest
from starlette.websockets import WebSocketDisconnect

from app.core import scanner_service as svc
from app.models.branch import Branch


def test_mobile_authenticates_in_first_frame_and_can_ping(client, db, make_tenant):
    shop, owner = make_tenant()
    branch = db.query(Branch).filter_by(client_id=shop.id).first()
    pair = svc.create_pairing_session(db, client_id=shop.id, branch_id=branch.id, counter_id=None, user_id=owner.id,
        module="retail_billing", connection_mode="wifi_lan", draft_token="test", request_base_url="http://testserver")
    connection = svc.connect_pairing_session(db, session_id=pair["session_id"], pairing_token=pair["pairing_token"], pairing_code=None, device_name="Test phone")
    db.commit()
    with client.websocket_connect(f'/ws/scanner/{pair["session_id"]}?role=mobile') as ws:
        ws.send_json({"type": "authenticate", "token": connection["scanner_token"]})
        assert ws.receive_json()["type"] == "ws.ready"
        ws.send_json({"type": "ping", "ts": 123})
        assert ws.receive_json() == {"type": "pong", "ts": 123}


@pytest.mark.parametrize('message', [{"type": "ping"}, {"type": "authenticate", "token": "invalid"}, []])
def test_no_broker_access_before_authentication(client, message):
    with client.websocket_connect('/ws/scanner/not-a-session?role=mobile') as ws:
        ws.send_json(message)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_query_string_bearer_is_rejected(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/ws/scanner/not-a-session?role=mobile&token=old-client'):
            pass
