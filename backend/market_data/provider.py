from datetime import timezone
from decimal import Decimal
import json
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field, field_validator

ENDPOINT = 'https://api.gold-api.com/price/XAU'
SOURCE = 'gold-api.com'


class GoldQuote(BaseModel):
    symbol: Literal['XAU']
    currency: Literal['USD']
    price: Decimal = Field(gt=0, allow_inf_nan=False, max_digits=24, decimal_places=12)
    updated_at: AwareDatetime = Field(alias='updatedAt')

    @field_validator('updated_at')
    @classmethod
    def normalize_utc(cls, value):
        return value.astimezone(timezone.utc)


class GoldAPIProvider:
    def __init__(self, timeout: float = 10):
        self.timeout = timeout

    async def fetch(self) -> GoldQuote:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(ENDPOINT)
            response.raise_for_status()
            return GoldQuote.model_validate(json.loads(response.text, parse_float=Decimal))
