#!/usr/bin/env bash
# DB 백업 (계획 K) — Supabase Postgres 의 public 스키마(우리 테이블 전부)를 파일 하나로 떠 둔다.
#
#   실행 (backend 에서):  bash scripts/backup_db.sh
#   결과: commute-housing/backups/YYYYMMDD_HHMM.dump  (+ 같은 이름 .txt: 테이블별 행 수 — 복구 확인용)
#
# - 접속 정보는 commute-housing/.env 의 DATABASE_URL 을 그대로 쓴다 (화면에 비밀번호를 찍지 않음).
# - public 스키마만: Supabase 내부 스키마(auth, storage …)는 우리가 만든 게 아니고 권한도 없어서 뺀다.
# - -Fc(압축 형식): pg_restore 로 표 하나만 골라 되살릴 수도 있다.
# - backups/ 는 .gitignore 에 들어 있다 (개인정보·용량).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
URL="$(grep -E '^DATABASE_URL=' "$ROOT/.env" | head -1 | cut -d= -f2- | tr -d '"' | sed 's#postgresql+asyncpg://#postgresql://#')"
if [ -z "$URL" ]; then echo "DATABASE_URL 을 .env 에서 못 찾았어요"; exit 1; fi
case "$URL" in *sslmode=*) ;; *\?*) URL="$URL&sslmode=require" ;; *) URL="$URL?sslmode=require" ;; esac

mkdir -p "$ROOT/backups"
STAMP="$(date +%Y%m%d_%H%M)"
OUT="$ROOT/backups/$STAMP.dump"

echo "[1/3] 백업 중... (몇 분)"
pg_dump "$URL" --format=custom --schema=public --no-owner --no-privileges --file="$OUT"

echo "[2/3] 테이블별 행 수 기록 (복구했을 때 같은지 비교용)"
psql "$URL" -At -F $'\t' -c "
  SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE schemaname='public' ORDER BY relname;" > "$ROOT/backups/$STAMP.txt"

echo "[3/3] 백업 파일 안 목록 확인"
N_TABLES=$(pg_restore --list "$OUT" | grep -c " TABLE DATA public ")
SIZE=$(du -h "$OUT" | cut -f1)
echo "완료: $OUT ($SIZE), 표 데이터 $N_TABLES개"
echo "행 수 기록: backups/$STAMP.txt"
cat "$ROOT/backups/$STAMP.txt"
