from dataclasses import MISSING, dataclass, field, fields
from enum import StrEnum
from pathlib import Path
from typing import Optional

MAX_SCAN_INTERVAL_SECONDS = 365 * 24 * 3600


class SequencingPlatform(StrEnum):
    """
    Sequencing platform ('illumina' or 'nanopore')
    """
    illumina = "illumina"
    nanopore = "nanopore"


class InstrumentType(StrEnum):
    """
    Instrument type
    """
    miseq = "miseq"
    i100 = "i100"
    nextseq = "nextseq"
    gridion = "gridion"
    promethion = "promethion"

    @property
    def platform(self) -> SequencingPlatform:
        if self in (InstrumentType.gridion, InstrumentType.promethion):
            return SequencingPlatform.nanopore
        return SequencingPlatform.illumina


@dataclass
class SequencingRun:
    """
    A sequencing run whose QC outputs are ready to be collected.

    `analysis_directory` holds the outputs of the sequencing run's analyses. There may be several:
    one for each pipeline that it was analyzed with.
    """
    sequencing_run_id: str
    analysis_directory: Path
    instrument_type: InstrumentType

    @property
    def platform(self) -> SequencingPlatform:
        return self.instrument_type.platform

    @property
    def sequencer_type(self) -> str:
        """
        The `sequencer_type` that our QC sites expect: the instrument type for Illumina
        sequencing runs, or 'nanopore'.
        """
        if self.platform == SequencingPlatform.nanopore:
            return str(self.platform)
        return str(self.instrument_type)


@dataclass(kw_only=True)
class Config:
    """
    Main application config.

    Fields without a default are required. Keys in the config file that don't have a field are
    ignored. If your collector needs others, make a subclass:

        @dataclass(kw_only=True)
        class MyConfig(qc_collector_core.Config):
            min_depth: int
            projects: list[str] = field(default_factory=list)

    If it needs a `__post_init__`, call `super().__post_init__()` in it.
    """
    analysis_by_run_dir: Path
    output_dir: Path
    scan_interval_seconds: float = 3600
    excluded_runs_list: Optional[Path] = None
    # Loaded from `excluded_runs_list`
    excluded_sequencing_runs: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.analysis_by_run_dir = Path(self.analysis_by_run_dir).absolute()
        self.output_dir = Path(self.output_dir).absolute()
        self.excluded_runs_list = Path(self.excluded_runs_list).absolute() if self.excluded_runs_list else None
        self.scan_interval_seconds = float(self.scan_interval_seconds)
        # Also false for NaN
        if not 0 < self.scan_interval_seconds <= MAX_SCAN_INTERVAL_SECONDS:
            raise ValueError(f"Invalid scan_interval_seconds: {self.scan_interval_seconds}")

    @classmethod
    def from_dict(cls, data: dict):
        """
        :raises ValueError: If a required key is missing or empty.
        """
        required = [f.name for f in fields(cls) if f.default is MISSING and f.default_factory is MISSING]
        missing = [name for name in required if data.get(name) in (None, '', [], {})]
        if missing:
            raise ValueError(f"Missing required config keys: {', '.join(missing)}")

        valid_fields = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in valid_fields})
