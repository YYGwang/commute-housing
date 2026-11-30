from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import create_token, get_current_user, verify_password
from app.db.database import get_pool

# 관리자 로그인 — 계정은 scripts/create_admin_user.py 로 만든다 (회원가입 화면 없음)
router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    email: str
    password: str


@router.post("/login")
async def login(body: LoginBody):
    pool = await get_pool()
    u = await pool.fetchrow("SELECT id, email, password_hash, role FROM admin_user WHERE email = $1",
                            body.email.strip().lower())
    # 이메일이 없을 때와 비밀번호가 틀릴 때 같은 메시지 (어느 쪽이 틀렸는지 알려주지 않음)
    if u is None or not verify_password(body.password, u["password_hash"]):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 맞지 않아요.")
    await pool.execute("UPDATE admin_user SET last_login_at = now() WHERE id = $1", u["id"])
    return {"access_token": create_token(u["id"], u["email"], u["role"]), "token_type": "bearer",
            "email": u["email"], "role": u["role"]}


@router.get("/me")
async def me(user: dict = Depends(get_current_user)):
    """토큰이 아직 유효한지 + 내 역할"""
    return user
