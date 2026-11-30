"""
관악구 연립다세대 전월세 실거래 3년 추세 분석 (멘토링 자료용, 서비스·챗봇에는 쓰지 않음).

기간: 2023-09 ~ 2026-08을 6개월씩 6구간으로 나눈다 (모든 구간이 6개월로 같도록 9월 시작)
  1구간 23.09~24.02 / 2구간 24.03~08 / 3구간 24.09~25.02 / 4구간 25.03~08 / 5구간 25.09~26.02 / 6구간 26.03~08

분석
  1) 월세화 추세: 구간별 전세 vs 월세 거래 비율 (조건 없음, 빈도)
  2) 월세 구간 분포: 월세 거래의 월세 금액 구간별 비율 (조건 없음, 빈도)
  3) 같은 조건끼리 비교: 원룸(전용 20~33㎡) + 보증금 2천만 이하 순수 월세만, 구간별 월세 분포 (상자 그림)
     → 1·2는 시기마다 거래된 집의 구성이 달라도 섞여 나온다. 3은 비슷한 집끼리만 비교해 그 영향을 줄인다

결과: commute-housing/analysis/ 폴더에 그래프 PNG 3장 + 표(CSV), 화면에 숫자 요약

실행 (backend 디렉토리에서):
    python3 scripts/analyze_gwanak_rent.py
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

OUT_DIR = os.path.join(os.path.dirname(__file__), "../../analysis")
PERIODS = [  # (이름, 시작, 끝 다음날)
    ("23.09~24.02", "2023-09-01", "2024-03-01"),
    ("24.03~08", "2024-03-01", "2024-09-01"),
    ("24.09~25.02", "2024-09-01", "2025-03-01"),
    ("25.03~08", "2025-03-01", "2025-09-01"),
    ("25.09~26.02", "2025-09-01", "2026-03-01"),
    ("26.03~08", "2026-03-01", "2026-09-01"),
]
RENT_BINS = [0, 40, 60, 80, 10**6]                      # 만원
RENT_LABELS = ["40만 미만", "40~60만", "60~80만", "80만 이상"]
ONEROOM_AREA = (20, 33)                                 # ㎡
PURE_MONTHLY_MAX_DEPOSIT = 2000                         # 만원


def set_korean_font():
    names = {f.name for f in font_manager.fontManager.ttflist}
    for cand in ["AppleGothic", "Apple SD Gothic Neo", "NanumGothic", "Malgun Gothic",
                 "Noto Sans CJK KR", "Noto Serif CJK KR", "Noto Sans CJK JP", "Noto Serif CJK JP"]:
        if cand in names:
            plt.rcParams["font.family"] = cand
            break
    plt.rcParams["axes.unicode_minus"] = False


def load_from_db() -> pd.DataFrame:
    import psycopg2
    url = os.getenv("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql+psycopg2://", "postgresql://")
    conn = psycopg2.connect(url, sslmode="require")
    df = pd.read_sql("""
        SELECT deal_date, contract_type, deposit_man_won, monthly_rent_man_won, area_m2
        FROM properties
        WHERE sigungu LIKE '%%관악구' AND deal_date >= '2023-09-01' AND deal_date < '2026-09-01'
    """, conn)
    conn.close()
    return df


def add_period(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    d = pd.to_datetime(df["deal_date"])
    df["구간"] = None
    for name, start, end in PERIODS:
        df.loc[(d >= start) & (d < end), "구간"] = name
    df = df.dropna(subset=["구간"])
    df["구간"] = pd.Categorical(df["구간"], [p[0] for p in PERIODS], ordered=True)
    for c in ["deposit_man_won", "monthly_rent_man_won", "area_m2"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def analysis_1(df):
    t = pd.crosstab(df["구간"], df["contract_type"])
    t = t.reindex(columns=["전세", "월세"], fill_value=0)
    share = (t.div(t.sum(axis=1), axis=0) * 100).round(1)
    fig, ax = plt.subplots(figsize=(9, 5))
    x = range(len(share))
    ax.bar(x, share["월세"], color="#ff7043", label="월세")
    ax.bar(x, share["전세"], bottom=share["월세"], color="#43a047", label="전세")
    for i, (m, n) in enumerate(zip(share["월세"], t.sum(axis=1))):
        ax.text(i, m / 2, f"{m:.0f}%", ha="center", va="center", color="white", fontweight="bold")
        ax.text(i, 101, f"n={n:,}", ha="center", va="bottom", fontsize=8, color="#555")
    ax.set_xticks(list(x), share.index.astype(str))
    ax.set_ylim(0, 108)
    ax.set_ylabel("거래 비율 (%)")
    ax.set_title("① 관악구 빌라 전월세 거래 중 월세 비율 (6개월 구간)")
    ax.legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "1_월세화_추세.png"), dpi=200)
    return pd.concat([t.add_suffix("_건수"), share.add_suffix("_%")], axis=1)


def analysis_2(df):
    m = df[df["contract_type"] == "월세"].copy()
    m["월세구간"] = pd.cut(m["monthly_rent_man_won"], RENT_BINS, right=False, labels=RENT_LABELS)
    t = pd.crosstab(m["구간"], m["월세구간"]).reindex(columns=RENT_LABELS, fill_value=0)
    share = (t.div(t.sum(axis=1), axis=0) * 100).round(1)
    colors = ["#c8e6c9", "#81c784", "#ffb74d", "#e64a19"]
    fig, ax = plt.subplots(figsize=(9, 5))
    x = list(range(len(share)))
    bottom = [0.0] * len(share)
    for col, color in zip(RENT_LABELS, colors):
        vals = share[col].tolist()
        ax.bar(x, vals, bottom=bottom, color=color, label=col)
        for i, (v, b) in enumerate(zip(vals, bottom)):
            if v >= 6:
                ax.text(i, b + v / 2, f"{v:.0f}%", ha="center", va="center", fontsize=8)
        bottom = [b + v for b, v in zip(bottom, vals)]
    for i, n in enumerate(t.sum(axis=1)):
        ax.text(i, 101, f"n={n:,}", ha="center", va="bottom", fontsize=8, color="#555")
    ax.set_xticks(x, share.index.astype(str))
    ax.set_ylim(0, 108)
    ax.set_ylabel("월세 거래 중 비율 (%)")
    ax.set_title("② 월세 금액 구간별 거래 비율 (조건 없음)")
    ax.legend(loc="center left", bbox_to_anchor=(1, 0.5))
    fig.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "2_월세_구간_분포.png"), dpi=200)
    return pd.concat([t.add_suffix("_건수"), share.add_suffix("_%")], axis=1)


def analysis_3(df):
    lo, hi = ONEROOM_AREA
    s = df[(df["contract_type"] == "월세") & df["area_m2"].between(lo, hi)
           & (df["deposit_man_won"] <= PURE_MONTHLY_MAX_DEPOSIT)]
    groups = [s.loc[s["구간"] == p[0], "monthly_rent_man_won"].dropna() for p in PERIODS]
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.boxplot(groups, showfliers=False, patch_artist=True,
               boxprops=dict(facecolor="#ffe0b2", color="#e65100"), medianprops=dict(color="#bf360c", linewidth=2))
    meds = [g.median() if len(g) else float("nan") for g in groups]
    for i, (g, med) in enumerate(zip(groups, meds), start=1):
        if len(g):
            ax.text(i, med, f" {med:.0f}만", va="bottom", ha="left", fontsize=9, color="#bf360c", fontweight="bold")
        ax.text(i, ax.get_ylim()[0], f"n={len(g):,}", ha="center", va="bottom", fontsize=8, color="#555")
    ax.set_xticks(range(1, len(PERIODS) + 1), [p[0] for p in PERIODS])
    ax.set_ylabel("월세 (만원)")
    ax.set_title(f"③ 같은 조건끼리: 원룸({lo}~{hi}㎡) · 보증금 {PURE_MONTHLY_MAX_DEPOSIT:,}만 이하 순수 월세\n"
                 "(상자 = 가운데 50% 거래, 굵은 선 = 중앙값)")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "3_같은조건_월세_분포.png"), dpi=200)
    q = s.groupby("구간", observed=False)["monthly_rent_man_won"].describe(percentiles=[.25, .5, .75])
    return q[["count", "25%", "50%", "75%"]].rename(columns={"count": "건수", "50%": "중앙값"})


def main(df: pd.DataFrame | None = None):
    os.makedirs(OUT_DIR, exist_ok=True)
    set_korean_font()
    if df is None:
        df = load_from_db()
    df = add_period(df)
    print(f"[데이터] 관악구 거래 {len(df):,}건 (2023-09 ~ 2026-08)\n")

    for title, fn, fname in [
        ("① 월세화 추세", analysis_1, "1_월세화_추세.csv"),
        ("② 월세 구간 분포 (조건 없음)", analysis_2, "2_월세_구간_분포.csv"),
        ("③ 같은 조건끼리 월세 분포", analysis_3, "3_같은조건_월세_분포.csv"),
    ]:
        table = fn(df)
        table.to_csv(os.path.join(OUT_DIR, fname), encoding="utf-8-sig")
        print(f"===== {title} =====\n{table.to_string()}\n")
    print(f"[저장] {os.path.abspath(OUT_DIR)} 에 PNG 3장 + CSV 3개")


if __name__ == "__main__":
    main()
