"""
asyncpg 연결 풀 관리
"""
import asyncio
import ssl
import asyncpg
from pgvector.asyncpg import register_vector
from app.core.config import settings

_pool: asyncpg.Pool | None = None

# DB 접속이 안 될 때 무한정 멈춰서 서버 전체가 먹통처럼 보이는 것을 막기 위한 타임아웃(초)
CONNECT_TIMEOUT = 10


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
        try:
            _pool = await asyncio.wait_for(
                asyncpg.create_pool(
                    db_url, min_size=2, max_size=10,
                    ssl=ssl_ctx,
                    statement_cache_size=0,
                    timeout=CONNECT_TIMEOUT,  # 개별 커넥션 연결 타임아웃
                    init=register_vector,  # 풀의 모든 연결에 vector 타입 등록
                ),
                timeout=CONNECT_TIMEOUT + 5,  # 전체 풀 생성에 대한 안전판
            )
        except asyncio.TimeoutError:
            raise RuntimeError(
                f"DB 연결이 {CONNECT_TIMEOUT}초 안에 완료되지 않았습니다. "
                f"네트워크(VPN/방화벽) 또는 DATABASE_URL 설정을 확인하세요."
            )
    return _pool


async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
