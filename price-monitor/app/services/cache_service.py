import redis
from typing import Optional

from app.config import get_settings

settings = get_settings()


class CacheService:
    def __init__(self):
        self.client = redis.from_url(settings.redis_url, decode_responses=True)

    def get_price(self, product_id: int) -> Optional[float]:
        key = f"price:{product_id}"
        value = self.client.get(key)
        if value is not None:
            return float(value)
        return None

    def set_price(self, product_id: int, price: float, ttl: int = 300) -> None:
        key = f"price:{product_id}"
        self.client.setex(key, ttl, str(price))

    def delete_price(self, product_id: int) -> None:
        key = f"price:{product_id}"
        self.client.delete(key)

    def get_product_data(self, product_id: int) -> Optional[dict]:
        key = f"product:{product_id}"
        value = self.client.get(key)
        if value is not None:
            import json
            return json.loads(value)
        return None

    def set_product_data(self, product_id: int, data: dict, ttl: int = 600) -> None:
        key = f"product:{product_id}"
        import json
        self.client.setex(key, ttl, json.dumps(data))

    def delete_product_data(self, product_id: int) -> None:
        key = f"product:{product_id}"
        self.client.delete(key)

    def check_health(self) -> bool:
        try:
            return self.client.ping()
        except Exception:
            return False


cache_service = CacheService()