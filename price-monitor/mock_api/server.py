import random
import asyncio
from aiohttp import web

PRODUCTS_DB = {
    "laptop": {"name": "Laptop", "base_price": 999.99, "variance": 200},
    "phone": {"name": "Smart Phone", "base_price": 699.99, "variance": 150},
    "headphones": {"name": "Headphones", "base_price": 149.99, "variance": 50},
    "tablet": {"name": "Tablet", "base_price": 449.99, "variance": 100},
    "camera": {"name": "Camera", "base_price": 799.99, "variance": 180},
}


async def get_price(request):
    product_id = request.match_info.get("product_id", "")
    
    if product_id in PRODUCTS_DB:
        product = PRODUCTS_DB[product_id]
        price = round(product["base_price"] + random.uniform(-product["variance"], product["variance"]), 2)
        return web.json_response({
            "product": product["name"],
            "price": price,
            "currency": "USD",
            "timestamp": asyncio.get_event_loop().time(),
        })
    
    fallback_price = round(random.uniform(10, 2000), 2)
    return web.json_response({
        "product": product_id,
        "price": fallback_price,
        "currency": "USD",
        "timestamp": asyncio.get_event_loop().time(),
    })


async def get_all_prices(request):
    result = []
    for pid, product in PRODUCTS_DB.items():
        price = round(product["base_price"] + random.uniform(-product["variance"], product["variance"]), 2)
        result.append({
            "product_id": pid,
            "name": product["name"],
            "price": price,
            "currency": "USD",
        })
    return web.json_response({"prices": result})


async def health(request):
    return web.json_response({"status": "ok"})


app = web.Application()
app.router.add_get("/api/prices/{product_id}", get_price)
app.router.add_get("/api/prices", get_all_prices)
app.router.add_get("/health", health)

if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=8080)