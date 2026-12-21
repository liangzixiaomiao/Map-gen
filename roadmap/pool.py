"""知识池的纯数据处理：名称归一化、相近名称匹配、把已掌握知识点归入前置知识。"""

import difflib
import re

from .schema import KnowledgePoint, Prerequisite, Roadmap

# 只剥掉“英文补充说明”，保留（一）（2）这类序号
ENGLISH_BRACKET = re.compile(r"[（(]\s*[A-Za-z][^）)]*[）)]")
# 注意保留 + 与 #，否则 C++ / C# 会被并成 C
PUNCTUATION = re.compile(r"[\s·・,，。、;；:：/\\|&＆\-—_'\"“”‘’]+")
# 带连接词的名称表示「两件事一起学」，不能靠包含关系并入单个知识点
JOINING = re.compile(r"[与和及、/&]")
LATIN_PLURAL = re.compile(r"(?:es|s)$")

# 有 85% 以上相似就当作同一个知识点
SIMILAR_RATIO = 0.85


def normalize(name: str) -> str:
    """统一括号、大小写、空白与标点，方便比较。"""
    text = str(name).replace("（", "(").replace("）", ")").strip().casefold()
    text = ENGLISH_BRACKET.sub("", text)
    return PUNCTUATION.sub("", text)


def variants(name: str) -> set[str]:
    """归一化后的写法集合，额外容忍英文复数（decorators / decorator）。"""
    base = normalize(name)
    if not base:
        return set()
    return {base, LATIN_PLURAL.sub("", base)}


def is_same(a: str, b: str) -> bool:
    """判断两个名称是不是同一个知识点：先比归一化写法，再看包含关系与相似度。"""
    left, right = variants(a), variants(b)
    if not left or not right:
        return False
    if left & right:
        return True
    joined = bool(JOINING.search(str(a)) or JOINING.search(str(b)))
    for x in left:
        for y in right:
            short, long = (x, y) if len(x) <= len(y) else (y, x)
            # 限定语 + 术语的写法（Python 装饰器 / Go 并发），短名作为后缀出现时直接算同一个；
            # 反过来「函数」对「函数式编程」不算，避免把上级概念误判成已掌握
            if not joined and len(short) >= 2 and len(short) < len(long) and long.endswith(short):
                return True
            if difflib.SequenceMatcher(None, x, y).ratio() >= SIMILAR_RATIO:
                return True
    return False


def find_match(name: str, existing: list[str]) -> str | None:
    """在已有名称里找第一个算同一个知识点的，返回那边的写法。"""
    for item in existing:
        if is_same(name, item):
            return item
    return None


def apply_pool(roadmap: Roadmap, pooled: list[str]) -> Roadmap:
    """知识池里已有的知识点：从学习路径挪到前置知识，并打上 mastered 标记。"""
    known = [str(item).strip() for item in pooled if str(item).strip()]
    if not known:
        return roadmap

    def mastered(name: str) -> bool:
        return any(is_same(name, item) for item in known)

    moved: list[KnowledgePoint] = []
    remaining: list = []
    for stage in roadmap.stages:
        keep = [kp for kp in stage.knowledge_points if not mastered(kp.name)]
        moved.extend(kp for kp in stage.knowledge_points if mastered(kp.name))
        if keep:
            stage.knowledge_points = keep
            remaining.append(stage)
    if remaining:
        roadmap.stages = remaining

    for kp in moved:
        if any(is_same(kp.name, item.name) for item in roadmap.prerequisites):
            continue
        roadmap.prerequisites.append(
            Prerequisite(name=kp.name, description="已掌握，可直接使用", level="必须", mastered=True)
        )

    for item in roadmap.prerequisites:
        if mastered(item.name):
            item.mastered = True

    return roadmap
