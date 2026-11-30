"""
금액 표기. 데이터는 '만원' 단위 정수인데, GPT가 단위를 바꾸다 0을 빠뜨린 일이 있었다
(보증금 30000만원 → "3000만원"이라고 답함). 그래서 도구 결과에 사람이 읽는 표기를 미리 만들어 넣고,
GPT는 그대로 옮겨 말하게 한다.
"""


def won(man_won) -> str | None:
    """만원 단위 정수 → '3억', '1억 6,800만', '500만', '0'"""
    if man_won is None:
        return None
    v = int(man_won)
    if v == 0:
        return "0"
    eok, man = divmod(v, 10000)
    if eok and man:
        return f"{eok}억 {man:,}만"
    if eok:
        return f"{eok}억"
    return f"{man:,}만"


def price(contract_type, deposit, monthly) -> str:
    """'월세 보증금 3억 / 월 26만', '전세 2억 8,000만'"""
    if contract_type == "전세" or not monthly:
        return f"전세 {won(deposit)}"
    return f"월세 보증금 {won(deposit)} / 월 {won(monthly)}"
