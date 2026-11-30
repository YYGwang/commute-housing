"""
관리자 화면 확인 기록 저장 (E) — 테이블: admin_session(점검 1회 = 질문지 답), admin_review(단계별 판단)
나중에 보정·평가셋으로 쓴다: 예) 통근 표본의 네이버 비교 분, Top 10 순위별 납득/이상함
"""
import json

from app.db.database import get_pool

STEPS = ("house", "commute", "life", "top10")


async def save_session(answers: dict, reviews: dict, note: str | None = None, session_id: int | None = None) -> int:
    """새 점검으로 저장하거나(session_id 없음) 기존 점검을 덮어쓴다. 저장한 id 반환"""
    pool = await get_pool()
    async with pool.acquire() as con, con.transaction():
        if session_id is None:
            session_id = await con.fetchval(
                "INSERT INTO admin_session (answers, note) VALUES ($1::jsonb, $2) RETURNING id",
                json.dumps(answers, ensure_ascii=False), note)
        else:
            ok = await con.fetchval(
                "UPDATE admin_session SET answers = $1::jsonb, note = $2 WHERE id = $3 RETURNING id",
                json.dumps(answers, ensure_ascii=False), note, session_id)
            if ok is None:
                raise ValueError(f"점검 기록 {session_id}번이 없어요.")
        for step in STEPS:
            r = reviews.get(step)
            if not r:
                continue
            detail = {k: v for k, v in r.items() if k not in ("status", "note")}
            await con.execute("""
                INSERT INTO admin_review (session_id, step, status, note, detail)
                VALUES ($1, $2, $3, $4, $5::jsonb)
                ON CONFLICT (session_id, step) DO UPDATE
                  SET status = EXCLUDED.status, note = EXCLUDED.note, detail = EXCLUDED.detail, created_at = now()""",
                session_id, step, r.get("status"), r.get("note"),
                json.dumps(detail, ensure_ascii=False) if detail else None)
    return session_id


async def list_sessions(limit: int = 30) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch("""
        SELECT s.id, s.created_at, s.answers->>'dest' AS dest, s.note,
               coalesce(jsonb_object_agg(r.step, r.status) FILTER (WHERE r.step IS NOT NULL), '{}'::jsonb) AS status
        FROM admin_session s LEFT JOIN admin_review r ON r.session_id = s.id
        GROUP BY s.id ORDER BY s.id DESC LIMIT $1""", limit)
    return [{"id": r["id"], "created_at": r["created_at"].isoformat(timespec="minutes"),
             "dest": r["dest"], "note": r["note"], "status": json.loads(r["status"])} for r in rows]


async def get_session(session_id: int) -> dict:
    pool = await get_pool()
    s = await pool.fetchrow("SELECT id, answers, note FROM admin_session WHERE id = $1", session_id)
    if s is None:
        raise ValueError(f"점검 기록 {session_id}번이 없어요.")
    reviews = {}
    for r in await pool.fetch("SELECT step, status, note, detail FROM admin_review WHERE session_id = $1", session_id):
        reviews[r["step"]] = {**(json.loads(r["detail"]) if r["detail"] else {}),
                              **({"status": r["status"]} if r["status"] else {}),
                              **({"note": r["note"]} if r["note"] else {})}
    return {"id": s["id"], "answers": json.loads(s["answers"]), "note": s["note"], "reviews": reviews}
