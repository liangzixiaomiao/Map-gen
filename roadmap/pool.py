"""知识池的纯数据处理：名称归一化、把已掌握知识点归入前置知识。"""

from .schema import KnowledgePoint, Prerequisite, Roadmap


def normalize(name: str) -> str:
    """忽略空格与大小写差异，避免同名知识点被当成两个。"""
    return "".join(str(name).split()).casefold()


def apply_pool(roadmap: Roadmap, pooled: list[str]) -> Roadmap:
    """知识池里已有的知识点：从学习路径挪到前置知识，并打上 mastered 标记。"""
    known = {normalize(item) for item in pooled if str(item).strip()}
    if not known:
        return roadmap

    moved: list[KnowledgePoint] = []
    remaining: list = []
    for stage in roadmap.stages:
        keep = [kp for kp in stage.knowledge_points if normalize(kp.name) not in known]
        moved.extend(kp for kp in stage.knowledge_points if normalize(kp.name) in known)
        if keep:
            stage.knowledge_points = keep
            remaining.append(stage)
    if remaining:
        roadmap.stages = remaining

    seen = {normalize(item.name) for item in roadmap.prerequisites}
    for kp in moved:
        key = normalize(kp.name)
        if key in seen:
            continue
        seen.add(key)
        roadmap.prerequisites.append(
            Prerequisite(name=kp.name, description="已掌握，可直接使用", level="必须", mastered=True)
        )

    for item in roadmap.prerequisites:
        if normalize(item.name) in known:
            item.mastered = True

    return roadmap
