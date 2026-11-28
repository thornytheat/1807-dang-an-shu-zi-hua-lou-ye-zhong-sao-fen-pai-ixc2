from collections import Counter
from .contracts import rescan_Placement, rescan_Dossier
from .rules import rescan_judge, rescan_demand_and_limits
from .solver import rescan_ranking, rescan_reconcile, rescan_knapsack
from ..profile import rescan_AREA_NAMES


def rescan_build_dossiers(candidates, disputes=()):
    """把逐实测候选按卷号汇总成处置卷宗；争议卷携带多份实测候选。"""
    dispute_map = {entry.reference: entry for entry in disputes}
    grouped = {}
    for candidate in candidates:
        grouped.setdefault(candidate.reference, []).append(candidate)
    dossiers = []
    for reference in sorted(grouped):
        variants = tuple(sorted(grouped[reference], key=lambda candidate: candidate.source_revision))
        disputed = reference in dispute_map
        disagreement = ()
        if disputed:
            actions = {candidate.prediction >= candidate.cutoff for candidate in variants}
            if len(actions) > 1:
                disagreement = ('DISPUTED_DISPOSITION_MISMATCH',)
        dossiers.append(rescan_Dossier(reference, variants[0].area, variants, disputed, disagreement))
    return tuple(dossiers)


def rescan_build_plan(candidates, budget, excluded=(), disputes=()):
    if not isinstance(budget, int) or isinstance(budget,bool) or not 0 <= budget <= 5000:
        raise ValueError('可用容量须为 0 至 5000 的整数')
    scope = set(excluded)
    if scope.difference(rescan_AREA_NAMES):
        raise ValueError('不可用分区不存在')
    dossiers = rescan_build_dossiers(candidates, disputes)
    placements = []
    quantities = Counter()

    rescan_remaining = budget
    eligible = []
    for dossier in rescan_ranking(dossiers):
        representative = dossier.representative()
        hard_reasons = dossier.hard_reasons
        if hard_reasons:
            placements.append(rescan_Placement(representative, 'manual', 0, None, hard_reasons, dossier))
        elif dossier.disagreement:
            # 各份实测得出的处置不同：转人工，不自动占用容量。
            placements.append(rescan_Placement(representative, 'manual', 0, None, dossier.disagreement, dossier))
        elif dossier.area in scope:
            placements.append(rescan_Placement(representative, 'held', 0, None, ('AREA_UNAVAILABLE',), dossier))
        elif all(candidate.prediction < candidate.cutoff for candidate in dossier.candidates):
            # 各份实测处置一致且均低于行动阈值。
            placements.append(rescan_Placement(representative, 'monitor', 0, None, ('BELOW_ACTION_THRESHOLD',), dossier))
        else:
            eligible.append(dossier)

    # 容量不足时按最坏情况总漏页风险最小化选择排入集合（0/1 背包）。
    chosen = rescan_knapsack(eligible, rescan_remaining)
    scheduled_refs = {dossier.reference for dossier in eligible if dossier.reference in chosen}

    sequence = 0
    # 已排入卷按风险上界降序给出本班执行顺序。
    ordered_scheduled = sorted((dossier for dossier in eligible if dossier.reference in scheduled_refs),
                               key=lambda dossier: (-dossier.worst_case_risk, dossier.area, dossier.reference))
    for dossier in ordered_scheduled:
        sequence += 1
        units = dossier.request
        rescan_remaining -= units
        quantities[dossier.area] += units
        resolution = ('DISPUTED_RESERVED_MAX_MINUTES',) if dossier.disputed else ('CAPACITY_RESERVED',)
        placements.append(rescan_Placement(dossier.representative(), 'scheduled', units, sequence, resolution, dossier))

    for dossier in eligible:
        if dossier.reference not in scheduled_refs:
            placements.append(rescan_Placement(dossier.representative(), 'waiting', 0, None, ('CAPACITY_SHORTFALL',), dossier))

    # 保持队列按确定顺序：非容量类处置在前，已排入按位置，等待卷按风险排序。
    front = [item for item in placements if item.state != 'waiting']
    waiting = sorted((item for item in placements if item.state == 'waiting'),
                     key=lambda item: (-item.dossier.worst_case_risk, item.candidate.area, item.candidate.reference))
    return rescan_reconcile(tuple(front) + tuple(waiting), budget, quantities)


def rescan_affected(before, after):
    rescan_previous = {rescan_item.candidate.reference: rescan_item for rescan_item in before.queue}
    if set(rescan_previous) != {rescan_item.candidate.reference for rescan_item in after.queue}:
        raise ValueError('待比较方案不属于同一批单据')
    return [{'reference': rescan_item.candidate.reference,'from': rescan_previous[rescan_item.candidate.reference].state,
             'to': rescan_item.state, 'units_delta': rescan_item.units-rescan_previous[rescan_item.candidate.reference].units}
            for rescan_item in after.queue if rescan_item.state != rescan_previous[rescan_item.candidate.reference].state or rescan_item.units != rescan_previous[rescan_item.candidate.reference].units]


def rescan_reserve_sensitivity(candidates, budget, scope, disputes=()):
    rescan_pool = tuple(candidates)
    rescan_scenarios = sorted({0, max(0,budget//2), budget, min(5000,budget+max(1,budget//4))})
    rescan_previous = None
    rescan_output = []
    for rescan_tests in rescan_scenarios:
        rescan_projected = rescan_build_plan(rescan_pool,rescan_tests,scope,disputes)
        rescan_totals = rescan_projected.summary()
        rescan_winner = {rescan_job.candidate.reference for rescan_job in rescan_projected.queue if rescan_job.state=='scheduled'}
        rescan_output.append({'capacity':rescan_tests,'used':rescan_totals['used'],'remaining':rescan_totals['remaining'],
                       'routed':sorted(rescan_winner),'gained':sorted(rescan_winner-rescan_previous) if rescan_previous is not None else [],
                       'lost':sorted(rescan_previous-rescan_winner) if rescan_previous is not None else []})
        rescan_previous = rescan_winner
    return rescan_output


def rescan_availability_impact(candidates, budget, disputes=()):
    rescan_frozen = tuple(candidates)
    rescan_actual = rescan_build_plan(rescan_frozen,budget,(),disputes)
    rescan_studies = []
    for area in rescan_AREA_NAMES:
        rescan_withheld = rescan_build_plan(rescan_frozen,budget,[area],disputes)
        rescan_changes = rescan_affected(rescan_actual,rescan_withheld)
        rescan_studies.append({'area':area,'released':rescan_actual.remaining-rescan_withheld.remaining,
                        'affected':len(rescan_changes),'released_from_area':dict(rescan_actual.area_usage)[area],
                        'newly_scheduled':sum(row['to']=='scheduled' and row['from']!='scheduled' for row in rescan_changes)})
    return rescan_studies
