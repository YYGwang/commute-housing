# AI 상담 에이전트 — LangGraph + LangSmith 재구축 설계서 (승인 대기용)

작성일: 2026-09-16
상태: **승인 대기 — 아직 라우트에 연결/실행하지 않음**

---

## 1. 배경 / 목표

기존에 GPT-4o의 함수 호출(tool calling)을 직접 반복문으로 돌리는 방식(`chat_agent.py`)으로 AI 상담 챗봇을 만들었다. 이걸 다음 두 가지로 격상한다.

1. **LangGraph 기반 명시적 그래프 구조** — "어떤 노드를 부를지"를 GPT-4o가 매턴 판단하는 흐름 자체는 유지하되, 그 흐름을 라이브러리(LangGraph)의 `StateGraph`로 표준화한다. 나중에 조건부 분기나 여러 노드 동시 실행(fan-out/fan-in) 같은 더 복잡한 그래프로 확장할 때 기반이 된다.
2. **LangSmith 기반 LLMOps** — 모든 LLM 호출·도구 호출·상태 변화가 LangSmith 대시보드에 자동으로 트레이싱되어, 실제로 어떤 도구가 언제 얼마나 호출됐는지, 실패율·응답시간 등을 관측할 수 있게 한다.

"헤르메스 게이트웨이" 항목은 사용자 확인 결과 스킵하기로 했다.

---

## 2. 아키텍처

```
사용자 메시지
    │
    ▼
┌─────────────┐   tool_calls 없음    ┌─────┐
│ agent 노드   │ ────────────────────▶│ END │
│ (GPT-4o,     │                      └─────┘
│  tools 바인딩)│
└─────────────┘
    │ tool_calls 있음
    ▼
┌─────────────┐
│ tools 노드   │──▶ NODE_MAP에서 실제 함수 실행
│              │     (agent/nodes.py의 기존 5개 노드 그대로 재사용)
└─────────────┘
    │
    └──────────── (다시 agent 노드로 돌아감, 최대 8회 반복)
```

- **agent 노드**: `ChatOpenAI(model="gpt-4o").bind_tools(TOOLS)` 호출 → 도구를 부를지, 바로 답할지 결정하는 라우터.
- **tools 노드**: 라우터가 고른 도구 이름을 보고 `NODE_MAP`에서 실제 파이썬 함수(우리 DB/모델/카카오 API 호출)를 실행. 결과 중 "액션"(지도/리스트 갱신용 payload)은 LLM에게는 안 보내고 그래프 상태(`state["action"]`)에만 실어서 최종 API 응답까지 전달.
- **노드 함수 5개는 전혀 손대지 않음** — `agent/nodes.py`의 `commute_search_node`, `semantic_search_node`, `area_stats_node`, `property_valuation_node`(너 모델), `amenity_node`(상권조회, 카카오 API)를 그대로 재사용한다. 즉 **실제 검색/예측/리포트 로직은 이번 리팩터로 전혀 바뀌지 않고, 그걸 오케스트레이션하는 방식만 바뀐다.**

## 3. 이미 작성된 파일 (아직 미연결·미실행)

| 파일 | 내용 |
|---|---|
| `app/services/agent/tools_config.py` | 기존 `chat_agent.py`에 있던 `SYSTEM_PROMPT`, `TOOLS`(OpenAI 함수스키마), `NODE_MAP`을 그대로 옮김. 로직 변경 없음. |
| `app/services/agent/graph.py` | LangGraph `StateGraph` 정의. `agent_node`, `tools_node`, 조건부 엣지(`route_after_agent`), `compiled_graph`, 그리고 기존 `run_chat()`과 동일한 인터페이스의 `run_chat_graph(message, history)` 제공. |
| `app/core/config.py` | `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT` 설정 추가 (키 없으면 자동 비활성). |

기존 `chat_agent.py`(도구 호출 반복문 버전)와 `app/api/routes/chat.py`(현재 `run_chat` 호출 중)는 **아직 그대로 남아있고 손대지 않았다** — 지금 서버는 여전히 이전 방식으로 동작 중이다.

## 4. 남은 작업 (승인 후 단계별로, 매 단계 완료 시 검수 요청)

| 단계 | 작업 | 위험도 |
|---|---|---|
| **A** | `backend/requirements.txt`에 `langgraph`, `langchain-openai`, `langchain-core`, `langsmith` 추가하고, 사용자 로컬 `.venv`에 설치 안내 | 낮음 (설치만, 코드 변경 없음) |
| **B** | `.env`에 `LANGCHAIN_API_KEY`(기존 발급받은 키), `LANGCHAIN_PROJECT` 추가 안내 | 낮음 |
| **C** | `app/api/routes/chat.py`에서 `run_chat` → `run_chat_graph`로 교체 (import만 변경) | 중간 — 여기서부터 실제로 새 그래프가 요청을 처리 |
| **D** | 로컬에서 서버 재시작 후 기존 3개 시나리오(통근검색/지역시세/매물평가) + 신규 상권조회 시나리오 재검증 | 중간 — 이 단계에서 실제 동작 여부 확인 |
| **E** | LangSmith 대시보드(`smith.langchain.com`)에서 프로젝트(`commute-housing-agent`)에 트레이스가 실제로 찍히는지 확인 | 낮음 |

**롤백 계획**: C단계에서 문제가 생기면 `chat.py`의 import를 `run_chat`(기존 버전)으로 되돌리기만 하면 즉시 이전 상태로 복귀 가능 — 기존 파일을 삭제하지 않고 그대로 두는 이유가 이것이다.

## 5. 확인이 필요한 전제

- LangSmith API 키가 이미 있다고 확인받음 — `.env`에 추가할 키 값을 사용자가 직접 넣어야 함 (Claude가 대신 발급/입력 불가).
- `langgraph`/`langchain-openai`/`langsmith` 패키지는 사용자 로컬 맥(`인터넷 연결된 로컬 환경`)에서 `pip install`해야 함 — 이 세션(샌드박스)은 외부 패키지 설치가 네트워크 정책으로 막혀있어 실제 실행 검증은 전부 사용자 로컬에서 진행.

---

**승인 요청**: 이 설계대로 A → E 순서로 진행해도 될까? 각 단계 끝날 때마다 결과를 보여주고 다음 단계로 넘어가기 전에 확인받겠다.
