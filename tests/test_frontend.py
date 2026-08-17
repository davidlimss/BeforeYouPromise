from __future__ import annotations

from fastapi.testclient import TestClient


def test_frontend_shell_is_served_at_root(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert '<div id="app"></div>' in response.text
    assert 'src="/static/js/app.js"' in response.text


def test_frontend_assets_are_same_origin_and_contain_required_states(
    client: TestClient,
) -> None:
    script = client.get("/static/js/app.js")
    styles = client.get("/static/styles.css")
    presentation = client.get("/static/js/presentation.js")

    assert script.status_code == 200
    assert styles.status_code == 200
    assert presentation.status_code == 200
    assert "uploadProductionData" in script.text
    assert "View technical analysis" in script.text
    assert "technical-details" in styles.text
    assert "SAFE_TO_PROMISE" in presentation.text
    assert "PROMISE_WITH_CHANGES" in presentation.text
    assert "DONT_PROMISE_THIS_DATE" in presentation.text
    assert "LOW_CONFIDENCE" in presentation.text
