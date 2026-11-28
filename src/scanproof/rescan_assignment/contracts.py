from dataclasses import dataclass, field

@dataclass(frozen=True, slots=True)
class rescan_Candidate:
    reference: str
    area: str
    prediction: float
    band: tuple[float,float]
    request: int
    priority: float
    reasons: tuple[str,...]
    cutoff: float
    signals: tuple[dict,...]
    deadline: int
    source_revision: int
    worst_case_risk: float = 0.0

    def public(self):
        return {'reference': self.reference, 'area': self.area, 'prediction': self.prediction,
                'band': self.band, 'request': self.request, 'priority': self.priority, 'reasons': self.reasons,
                'cutoff': self.cutoff, 'signals': self.signals, 'deadline': self.deadline,
                'source_revision': self.source_revision, 'worst_case_risk': round(self.worst_case_risk, 8)}

@dataclass(frozen=True, slots=True)
class rescan_Dossier:
    """同一卷号的试算汇总：普通卷含一份候选，争议卷含各份实测对应的候选。"""
    reference: str
    area: str
    candidates: tuple[rescan_Candidate,...]
    disputed: bool
    disagreement: tuple[str,...] = field(default=())

    @property
    def source_revision(self):
        return self.candidates[0].source_revision

    @property
    def request(self):
        # 多份实测都应重扫但用时不同：按任一份实测都不能超出预留分钟，取最大用时。
        return max(candidate.request for candidate in self.candidates)

    @property
    def deadline(self):
        return min(candidate.deadline for candidate in self.candidates)

    @property
    def worst_case_risk(self):
        # 最坏情况：取各份实测漏页风险的上界。
        return max(candidate.worst_case_risk for candidate in self.candidates)

    @property
    def hard_reasons(self):
        # 任一实测触发的硬性复核原因都需带到处置层。
        reasons = []
        for candidate in self.candidates:
            for reason in candidate.reasons:
                if reason not in reasons:
                    reasons.append(reason)
        return tuple(reasons)

    def representative(self):
        # 取风险上界最高的一份作为展示代表。
        return max(self.candidates, key=lambda candidate: (candidate.worst_case_risk, candidate.prediction, candidate.source_revision))

@dataclass(frozen=True, slots=True)
class rescan_Placement:
    candidate: rescan_Candidate
    state: str
    units: int
    position: int | None
    resolution: tuple[str,...]
    dossier: rescan_Dossier | None = None

    def public(self):
        return {**self.candidate.public(), 'state': self.state, 'units': self.units,
                'position': self.position, 'resolution': self.resolution}

@dataclass(frozen=True, slots=True)
class rescan_Plan:
    budget: int
    remaining: int
    queue: tuple[rescan_Placement,...]
    area_usage: tuple[tuple[str,int],...]

    def summary(self):
        rescan_totals = {}
        for rescan_item in self.queue:
            rescan_totals[rescan_item.state] = rescan_totals.get(rescan_item.state, 0) + 1
        return {'capacity': self.budget, 'used': self.budget-self.remaining, 'remaining': self.remaining,
                'states': rescan_totals, 'by_area': dict(self.area_usage), 'total': len(self.queue)}
