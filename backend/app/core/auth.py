"""
관리자 로그인 (JWT) + 권한 (role: admin / viewer)

흐름: 로그인(이메일·비밀번호) → 비밀번호 해시 비교(bcrypt) → 토큰(JWT, 만료 있음) 발급
     → 이후 요청마다 헤더 `Authorization: Bearer <토큰>` → get_current_user 가 검사
- 토큰 없음·잘못됨·만료 → 401 (누구인지 모름 = 로그인 필요)
- 로그인은 했지만 역할이 부족 → 403 (누구인지는 앎 = 권한 없음)
"""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings

ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())


def _secret() -> str:
    if len(settings.JWT_SECRET) < 32:
        raise HTTPException(status_code=500, detail="서버 설정 오류: .env 의 JWT_SECRET 을 32자 이상으로 넣어 주세요.")
    return settings.JWT_SECRET


def create_token(user_id: int, email: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "email": email, "role": role,
               "iat": now, "exp": now + timedelta(minutes=settings.JWT_EXPIRE_MIN)}
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def get_current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if cred is None:
        raise HTTPException(status_code=401, detail="로그인이 필요해요.", headers={"WWW-Authenticate": "Bearer"})
    try:
        p = jwt.decode(cred.credentials, _secret(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="로그인이 만료됐어요. 다시 로그인해 주세요.", headers={"WWW-Authenticate": "Bearer"})
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="로그인 정보가 올바르지 않아요.", headers={"WWW-Authenticate": "Bearer"})
    return {"id": int(p["sub"]), "email": p["email"], "role": p["role"]}


def require_role(*roles: str):
    """사용법: Depends(require_role("admin")) — 역할이 목록에 없으면 403"""
    def checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail=f"권한이 없어요 (필요: {', '.join(roles)} / 내 역할: {user['role']}).")
        return user
    return checker
