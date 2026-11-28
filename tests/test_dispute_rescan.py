"""争议实测与最坏情况容量分派规则测试。"""
from dataclasses import replace
from datetime import timedelta
import pytest

from scanproof.volume_index.contracts import rescan_Dispute
from scanproof.scanning_log.timeline import rescan_visible_versions
from scanproof.rescan_assignment.service import rescan_build_plan, rescan_build_dossiers
from scanproof.profile import rescan_BASE_CAPACITY


def _plain_candidates(session):
    return [c for c in session.candidates if c.reasons == ()]


def test_live_dispute_volume_is_not_quarantined_but_enters_trial(session):
    # 规则1：同卷同版实测冲突仍参与本班重扫试算。
    dispute = next(entry for entry in session.disputes if entry.reference == 'SCA-00305')
    assert len(dispute.variants) == 2
    plan = session.preview()[1]
    placed = next(item for item in plan.queue if item.candidate.reference == 'SCA-00305')
    assert placed.state in {'scheduled', 'waiting', 'manual', 'monitor'}
    assert placed.dossier is not None and placed.dossier.disputed


def test_late_measurement_is_invisible_before_receipt(session):
    # 规则2：迟到实测只影响收件后的试算。
    all_records = session.source.rows + tuple(
        record for entry in session.disputes for record in entry.variants)
    visible = rescan_visible_versions(all_records, session.clock.scored)
    assert all(row.reference != 'SCA-00306' for row in visible)
    assert all(row.reference != 'SCA-00306' for row in session.replay.live)
    # 收件后立即可见。
    after = session.clock.scored + timedelta(days=2)
    visible_after = rescan_visible_versions(all_records, after)
    assert any(row.reference == 'SCA-00306' for row in visible_after)


def test_disputed_versions_never_reach_training_windows(session):
    # 规则3：有争议的版本不进训练/校准/留出。
    keys = session.source.dispute_keys
    assert keys, '样例数据应包含争议键'
    for window in (session.replay.fit, session.replay.calibration, session.replay.audit):
        window_keys = {(row.reference, row.revision) for row in window.booked}
        assert window_keys.isdisjoint(keys)
    assert any(reason == 'DISPUTED_VERSION'
               for window in (session.replay.fit, session.replay.calibration, session.replay.audit)
               for _, reason in window.excluded)
    # 争议卷仍在待处置队列里。
    live_refs = {row.reference for row in session.replay.live}
    assert 'SCA-00305' in live_refs


def test_disagreeing_dispositions_route_to_manual(session):
    # 规则4：各份实测处置不同 -> 转人工，且不占容量。
    base = next(c for c in _plain_candidates(session) if c.prediction >= c.cutoff)
    high = replace(base, reference='ZZ-DSP', source_revision=1)
    low = replace(base, reference='ZZ-DSP', source_revision=1, prediction=0.01, worst_case_risk=0.02)
    dispute = rescan_Dispute('ZZ-DSP', 1, ())
    plan = rescan_build_plan([high, low], rescan_BASE_CAPACITY, (), (dispute,))
    item = next(p for p in plan.queue if p.candidate.reference == 'ZZ-DSP')
    assert item.state == 'manual'
    assert item.resolution == ('DISPUTED_DISPOSITION_MISMATCH',)
    assert item.units == 0


def test_agreed_rescan_uses_max_minutes_across_measurements(session):
    # 规则5：都该重扫但用时不同，按任一份实测都不能超出预留分钟。
    base = next(c for c in _plain_candidates(session) if c.prediction >= c.cutoff)
    short = replace(base, reference='ZZ-MAX', source_revision=1, request=12)
    long = replace(base, reference='ZZ-MAX', source_revision=1, request=20)
    dispute = rescan_Dispute('ZZ-MAX', 1, ())
    plan = rescan_build_plan([short, long], rescan_BASE_CAPACITY, (), (dispute,))
    item = next(p for p in plan.queue if p.candidate.reference == 'ZZ-MAX')
    assert item.state == 'scheduled'
    assert item.units == 20
    assert item.resolution == ('DISPUTED_RESERVED_MAX_MINUTES',)


def test_agreed_monitor_dispute_stays_out_of_capacity(session):
    # 规则4 补充：处置一致且均为持续观测时，不占容量。
    base = next(c for c in _plain_candidates(session))
    low_a = replace(base, reference='ZZ-MON', source_revision=1, prediction=0.01, cutoff=0.5)
    low_b = replace(base, reference='ZZ-MON', source_revision=1, prediction=0.02, cutoff=0.5)
    dispute = rescan_Dispute('ZZ-MON', 1, ())
    plan = rescan_build_plan([low_a, low_b], rescan_BASE_CAPACITY, (), (dispute,))
    item = next(p for p in plan.queue if p.candidate.reference == 'ZZ-MON')
    assert item.state == 'monitor' and item.units == 0


def test_knapsack_minimizes_worst_case_missed_page_risk(session):
    # 规则7：容量不足时，未排卷在最坏情况下的总漏页风险被尽量压低。
    base = _plain_candidates(session)[0]
    high = replace(base, reference='ZZ-HI', request=10, worst_case_risk=0.9)
    low = replace(base, reference='ZZ-LO', request=10, worst_case_risk=0.2)
    plan = rescan_build_plan([high, low], 10)
    states = {p.candidate.reference: p.state for p in plan.queue
              if p.candidate.reference in ('ZZ-HI', 'ZZ-LO')}
    assert states == {'ZZ-HI': 'scheduled', 'ZZ-LO': 'waiting'}
    # 容量只够一个时，留下的必须是风险较小者。
    left_behind = sum(p.candidate.worst_case_risk for p in plan.queue if p.state == 'waiting')
    assert left_behind == pytest.approx(0.2)


def test_knapsack_prefers_higher_value_density_combination(session):
    base = _plain_candidates(session)[0]
    # 高风险小卷 vs 两个合计更优的组合。
    big = replace(base, reference='ZZ-BIG', request=10, worst_case_risk=0.55)
    small_a = replace(base, reference='ZZ-SA', request=5, worst_case_risk=0.4)
    small_b = replace(base, reference='ZZ-SB', request=5, worst_case_risk=0.4)
    plan = rescan_build_plan([big, small_a, small_b], 10)
    states = {p.candidate.reference: p.state for p in plan.queue
              if p.candidate.reference.startswith('ZZ-')}
    assert states['ZZ-SA'] == 'scheduled' and states['ZZ-SB'] == 'scheduled'
    assert states['ZZ-BIG'] == 'waiting'


def test_knapsack_is_deterministic_and_order_independent(session):
    base = _plain_candidates(session)[0]
    dossiers = [
        replace(base, reference='ZZ-K1', request=7, worst_case_risk=0.3),
        replace(base, reference='ZZ-K2', request=6, worst_case_risk=0.3),
        replace(base, reference='ZZ-K3', request=5, worst_case_risk=0.3),
    ]
    first = rescan_build_plan(dossiers, 10)
    second = rescan_build_plan(list(reversed(dossiers)), 10)
    assert [(p.candidate.reference, p.state, p.units) for p in first.queue] == \
           [(p.candidate.reference, p.state, p.units) for p in second.queue]


def test_disputed_volume_can_win_capacity_over_plain_volume(session):
    # 规则6：争议卷参与容量竞争，高风险时可挤入，不再被一刀切扣下。
    base = _plain_candidates(session)[0]
    disputed = replace(base, reference='ZZ-DH', source_revision=1, request=10, worst_case_risk=0.95)
    plain = replace(base, reference='ZZ-PL', request=10, worst_case_risk=0.1)
    dispute = rescan_Dispute('ZZ-DH', 1, ())
    plan = rescan_build_plan([disputed, plain], 10, (), (dispute,))
    states = {p.candidate.reference: p.state for p in plan.queue
              if p.candidate.reference in ('ZZ-DH', 'ZZ-PL')}
    assert states['ZZ-DH'] == 'scheduled' and states['ZZ-PL'] == 'waiting'


def test_reconciliation_conserves_capacity_with_disputes(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY, (), session.disputes)
    used = sum(item.units for item in plan.queue)
    assert used + plan.remaining == rescan_BASE_CAPACITY
    assert used == sum(value for _, value in plan.area_usage)
    for item in plan.queue:
        if item.state == 'scheduled':
            assert item.units == item.dossier.request
        else:
            assert item.units == 0


def test_dossier_aggregates_worst_case_risk_and_deadline(session):
    base = _plain_candidates(session)[0]
    a = replace(base, reference='ZZ-AGG', source_revision=1, request=8, worst_case_risk=0.4, deadline=30)
    b = replace(base, reference='ZZ-AGG', source_revision=1, request=15, worst_case_risk=0.7, deadline=22)
    dossier = rescan_build_dossiers([a, b], (rescan_Dispute('ZZ-AGG', 1, ()),))[0]
    assert dossier.disputed
    assert dossier.request == 15
    assert dossier.worst_case_risk == pytest.approx(0.7)
    assert dossier.deadline == 22


def test_delivery_reconciles_with_dispute_channel(session):
    batch = session.source
    assert batch.reconciles
    assert len(batch.rows) + len(batch.rejected) == batch.delivery_count
    # 争议卷同时拥有隔离回执和争议通道，不丢失任何物理交付行。
    covered = {row for entry in batch.rejected for row in [entry.row]} | \
              {record.row for record in batch.rows} | \
              {record.row for entry in batch.disputes for record in entry.variants}
    assert len(covered) == batch.delivery_count
