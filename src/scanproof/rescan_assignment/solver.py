from .contracts import rescan_Plan
from ..profile import rescan_AREA_NAMES


def rescan_ranking(items):
    """确定性排序：风险上界高者优先，同风险按卷号。供展示与稳定回退使用。"""
    items = tuple(items)
    return tuple(sorted(items, key=lambda dossier: (-dossier.worst_case_risk, dossier.area, dossier.reference)))


def rescan_knapsack(items, budget):
    """0/1 背包：容量受限下使未排入卷在最坏情况下的总漏页风险尽量低。

    等价于在不超过预算的前提下，最大化已排入卷的最坏情况风险之和。
    权重为整数分钟，价值为各卷最坏情况漏页风险。同价值时优先更省容量、
    卷号字典序更小的组合，保证结果可回放、与输入顺序无关。
    返回选中卷宗的卷号集合。
    """
    # 固定处理顺序，使结果不依赖调用方传入顺序。
    pool = tuple(sorted(items, key=lambda dossier: (dossier.reference, dossier.source_revision)))
    if budget < 0:
        raise ValueError('容量不能为负')
    n = len(pool)
    neg_inf = float('-inf')
    # 完整 DP 表：value[i][c] 为只考虑前 i 个卷宗、容量刻度 c 时的最优风险值。
    value = [[neg_inf] * (budget + 1) for _ in range(n + 1)]
    used = [[0] * (budget + 1) for _ in range(n + 1)]
    value[0][0] = 0.0
    for index, dossier in enumerate(pool, start=1):
        weight = dossier.request
        gain = dossier.worst_case_risk
        for capacity in range(budget + 1):
            # 不选当前卷宗。
            value[index][capacity] = value[index - 1][capacity]
            used[index][capacity] = used[index - 1][capacity]
            if capacity < weight or value[index - 1][capacity - weight] == neg_inf:
                continue
            candidate_value = value[index - 1][capacity - weight] + gain
            candidate_used = used[index - 1][capacity - weight] + weight
            if value[index][capacity] == neg_inf or \
                    (round(candidate_value, 12), -candidate_used) > \
                    (round(value[index][capacity], 12), -used[index][capacity]):
                value[index][capacity] = candidate_value
                used[index][capacity] = candidate_used
    # 在所有可行刻度中取风险值最高、同值下最省容量者。
    best_capacity = 0
    for capacity in range(1, budget + 1):
        if value[n][capacity] == neg_inf:
            continue
        if (round(value[n][capacity], 12), -used[n][capacity]) > \
                (round(value[n][best_capacity], 12), -used[n][best_capacity]):
            best_capacity = capacity
    chosen = set()
    trace = best_capacity
    for index in range(n, 0, -1):
        if value[index][trace] != value[index - 1][trace] or used[index][trace] != used[index - 1][trace]:
            chosen.add(pool[index - 1].reference)
            trace -= pool[index - 1].request
    return frozenset(chosen)


def rescan_reconcile(placements, budget, quantities):
    rescan_booked = sum(rescan_item.units for rescan_item in placements)
    rescan_identifiers = {rescan_item.candidate.reference for rescan_item in placements}
    if len(rescan_identifiers) != len(placements):
        raise ValueError('方案中存在重复单号')
    if rescan_booked != sum(quantities.values()) or not 0 <= rescan_booked <= budget:
        raise ValueError('方案容量不守恒')
    for rescan_item in placements:
        if (rescan_item.state == 'scheduled') != (rescan_item.units > 0):
            raise ValueError('单据状态与预留量冲突')
        if rescan_item.units and rescan_item.dossier is not None:
            if rescan_item.units != rescan_item.dossier.request:
                raise ValueError('存在被拆分的业务单据')
        elif rescan_item.units and rescan_item.units != rescan_item.candidate.request:
            raise ValueError('存在被拆分的业务单据')
    return rescan_Plan(budget, budget-rescan_booked, tuple(placements),
                       tuple((area, quantities[area]) for area in rescan_AREA_NAMES))
