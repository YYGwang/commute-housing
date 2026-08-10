"""
asyncpg 연결 풀 관리
"""
import ssl
import asyncpg
from pgvector.asyncpg import register_vector
from app.core.config import settings

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        # asyncpg는 postgresql:// 스키마 사용
        db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        # Supabase pooler: SSL 필요하나 인증서 검증 생략
        ssl_ctx = None
        if "supabase" in db_url:
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
        _pool = await asyncpg.create_pool(
            db_url, min_size=2, max_size=10,
            ssl=ssl_ctx,
            statement_cache_size=0,
            init=register_vector,  # 풀의 모든 연결에 vector 타입 등록
        )
    return _pool


async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
