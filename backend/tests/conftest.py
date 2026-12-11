"""Keep API tests off the developer's render-capability port."""

import pytest


@pytest.fixture(autouse=True)
def render_info_offline(monkeypatch):
    async def refresh(self):
        return self.reported

    monkeypatch.setattr("app.render_info.RenderInfoClient.refresh", refresh)
