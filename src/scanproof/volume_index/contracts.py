from dataclasses import dataclass, field
from datetime import datetime

@dataclass(frozen=True, slots=True)
class rescan_Record:
    reference: str
    area: str
    happened: datetime
    received: datetime
    revision: int
    resolved: datetime | None
    outcome: float | None
    readings: tuple[float, ...]
    row: int
    censored: bool = False

    def public(self):
        return {'reference': self.reference, 'area': self.area, 'happened': self.happened.isoformat(),
                'received': self.received.isoformat(), 'revision': self.revision, 'row': self.row}

    def identity(self):
        return self.reference, self.revision

    def payload(self):
        return (self.reference, self.area, self.happened, self.received, self.revision,
                self.resolved, self.outcome, self.readings, self.censored)

@dataclass(frozen=True, slots=True)
class rescan_Rejection:
    row: int
    reference: str
    reason: str
    detail: str

@dataclass(frozen=True, slots=True)
class rescan_Dispute:
    """同卷同版多份实测：不做整卷隔离，保留各版本供本班试算与人工裁决。"""
    reference: str
    revision: int
    variants: tuple[rescan_Record, ...]

    def key(self):
        return self.reference, self.revision

    def public(self):
        return {'reference': self.reference, 'revision': self.revision,
                'rows': tuple(record.row for record in self.variants),
                'variants': tuple(record.public() for record in self.variants)}

@dataclass(frozen=True, slots=True)
class rescan_ImportBatch:
    rows: tuple[rescan_Record, ...]
    rejected: tuple[rescan_Rejection, ...]
    delivery_count: int
    digest: str
    disputes: tuple[rescan_Dispute, ...] = field(default=(), kw_only=True)

    @property
    def dispute_keys(self):
        return {entry.key() for entry in self.disputes}

    @property
    def reconciles(self):
        # 每个交付物理行恰好落一处：正常入账（rows）或隔离回执（rejected）。
        # 争议卷在 rejected 留有 REVISION_CONFLICT 回执，同时其实测保留在 disputes 供试算。
        return len(self.rows) + len(self.rejected) == self.delivery_count
