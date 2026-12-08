"""Run once; schedule externally with cron or a deployment scheduler."""
import asyncio
import json

from backend.config import Settings
from backend.market_data.provider import GoldAPIProvider
from backend.market_data.repository import GoldRepository
from backend.market_data.service import sync_gold_price
from backend.research_agent.storage.sqlite import Database


async def main():
    settings = Settings()
    repository = GoldRepository(Database(settings.sqlite_path), settings.gold_stale_after_seconds)
    snapshot = await sync_gold_price(repository, GoldAPIProvider(settings.gold_http_timeout_seconds))
    print(json.dumps(snapshot))


if __name__ == '__main__':
    asyncio.run(main())
