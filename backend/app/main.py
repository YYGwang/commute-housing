from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.routes.transit import router as transit_router
from app.api.routes.geocode import router as geocode_router
from app.api.routes.search import router as search_router
from app.api.routes.route import router as route_router
from app.api.routes.valuation import router as valuation_router
from app.api.routes.chat import router as chat_router
from app.api.routes.amenities import router as amenities_router
from app.api.routes.admin import router as admin_router
from app.api.routes.auth import router as auth_router
from app.db.database import get_pool, close_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 앱 시작 시: DB 연결 풀 초기화
    await get_pool()
    yield
    # 앱 종료 시: 풀 정리
    await close_pool()


app = FastAPI(
    title="Commute Housing API",
    description="통근 시간 기반 주거 추천 시스템",
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(transit_router)
app.include_router(geocode_router)
app.include_router(search_router)
app.include_router(route_router)
app.include_router(valuation_router)
app.include_router(chat_router)
app.include_router(amenities_router)
app.include_router(admin_router)
app.include_router(auth_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
