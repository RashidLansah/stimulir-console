import httpx
import pytest


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, json_data=None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        # Our client under test uses `resp.text` as a cheap "has body" check.
        self.text = text if text else ("{}" if json_data is not None else "")

    def json(self):
        return self._json_data


class _FakeAsyncClient:
    def __init__(self, *, expected_urls: list[str], responses: list[_FakeResponse]):
        self._expected_urls = expected_urls
        self._responses = responses
        self.requests: list[tuple[str, str, dict | None]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def request(self, method: str, url: str, json=None, headers=None):
        self.requests.append((method, url, json))
        if self._expected_urls:
            exp = self._expected_urls.pop(0)
            assert url == exp
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_notion_client_get_me_uses_rest_api(monkeypatch):
    from app.services.notion_mcp import NotionMCPClient

    expected = ["https://api.notion.com/v1/users/me"]
    responses = [_FakeResponse(status_code=200, json_data={"id": "u1", "type": "person", "name": "T"})]

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected_urls=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    client = NotionMCPClient(integration_token="secret_xxx", api_base_url="https://api.notion.com")
    me = await client.get_me()
    assert me["id"] == "u1"


@pytest.mark.asyncio
async def test_notion_client_search_uses_v1_search(monkeypatch):
    from app.services.notion_mcp import NotionMCPClient

    expected = ["https://api.notion.com/v1/search"]
    responses = [_FakeResponse(status_code=200, json_data={"results": [{"id": "p1"}]})]

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected_urls=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    client = NotionMCPClient(integration_token="secret_xxx", api_base_url="https://api.notion.com")
    results = await client.search("stimulir")
    assert results and results[0]["id"] == "p1"
