"""切口 13：四块半截帧禁出完整正式（乙路径，已接线）。

缺块丁字节的截断半帧在 domain/truncation.py 做结构识别，group_codec 拒绝
补零冒充，preview/submit 把它单独剥离进废组匣持久化留证；同批合规组照常
进正式播出册，两册独立、不连坐、不产出空洞完整行。
"""

CUT_ID = 13
TITLE = "入轨日志半写禁出完整正式"
SYMPTOM = "日志半写却出完整正式"


def wired() -> bool:
    return True
