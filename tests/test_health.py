import asyncio

from httpx import ASGITransport, AsyncClient, Response

from massey_rag_demo.main import app


async def get_health() -> Response:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.get("/health")


def test_health() -> None:
    response = asyncio.run(get_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
