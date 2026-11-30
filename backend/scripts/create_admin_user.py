"""
관리자 계정 만들기 / 비밀번호·역할 바꾸기 (회원가입 화면 대신)

  python scripts/create_admin_user.py --email me@example.com --role admin
  python scripts/create_admin_user.py --email friend@example.com --role viewer

비밀번호는 화면에 안 보이게 입력받고, DB 에는 bcrypt 해시만 저장한다.
같은 이메일이 있으면 비밀번호·역할을 새로 바꾼다.
"""
import argparse
import asyncio
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.auth import hash_password  # noqa: E402
from app.db.database import close_pool, get_pool  # noqa: E402


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--role", choices=["admin", "viewer"], default="admin")
    a = ap.parse_args()

    pw = getpass.getpass("비밀번호 (8자 이상): ")
    if len(pw) < 8:
        sys.exit("비밀번호는 8자 이상이어야 해요.")
    if pw != getpass.getpass("비밀번호 다시: "):
        sys.exit("두 비밀번호가 달라요.")

    pool = await get_pool()
    row = await pool.fetchrow("""
        INSERT INTO admin_user (email, password_hash, role) VALUES ($1, $2, $3)
        ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role
        RETURNING id, (xmax = 0) AS created""", a.email.strip().lower(), hash_password(pw), a.role)
    print(f"{'만들었어요' if row['created'] else '바꿨어요'}: {a.email} ({a.role}), id={row['id']}")
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
