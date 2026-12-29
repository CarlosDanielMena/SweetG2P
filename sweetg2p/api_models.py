"""Request bodies and validation shared by the local API."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field, StrictInt, model_validator

class RuleDiscoveryRequest(BaseModel):
    mode: Literal['standard', 'extended', 'iterative', 'phoneme', 'multi', 'hybrid', 'quick', 'deep', 'safe', 'exploratory'] = 'standard'
    max_grapheme: StrictInt = Field(default=4, ge=3, le=6)
    max_phoneme: StrictInt = Field(default=4, ge=3, le=6)
    max_context: StrictInt = Field(default=3, ge=1, le=5)
    max_candidates: StrictInt | None = Field(default=1000, ge=130, le=50000)
    include_singletons: bool = False
    max_steps: StrictInt | None = Field(default=10, ge=1, le=500)
    max_risk_words: StrictInt = Field(default=5, ge=1, le=20)
    include_pairs: bool = True
    algorithms: list[Literal['standard', 'extended', 'phoneme', 'multi']] | None = Field(default=None, min_length=1, max_length=4)

    @model_validator(mode='after')
    def validate_accepted_rule_budget(self):
        # Null means no accepted-rule cap, not an unbounded candidate search.
        # Keep legacy and exploratory request limits unchanged.
        if self.mode != 'safe' and (self.max_steps is None or self.max_steps > 50):
            raise ValueError('Only Safe Discovery supports an accepted-rule budget above 50 or no cap.')
        return self


class SafeDiscoveryRecheckStep(BaseModel):
    step: StrictInt = Field(ge=1)
    mode: Literal['standard','extended','phoneme','multi']
    rules: list[str] = Field(min_length=1,max_length=2)
    gain: StrictInt
    correct: StrictInt
    phoneme_errors_reduced: StrictInt
    improved_words: list[str]
    phoneme_improved_words: list[str]
    paired: dict[str, int]
    accepted_rules: StrictInt = Field(ge=1)


class SafeDiscoveryRetainedReport(BaseModel):
    safe_discovery_version: Literal[1]
    safety_policy_version: StrictInt | None = None
    input_hashes: dict[str, str]
    rules_active_sha: str | None = None
    map_rules_before: StrictInt = Field(ge=0)
    map_rules_after: StrictInt = Field(ge=0)
    baseline: dict[str, int]
    final: dict[str, int]
    paired: dict[str, int]
    accepted_rules: StrictInt = Field(ge=0)
    steps: list[SafeDiscoveryRecheckStep]


class SafeDiscoveryRecheckRequest(BaseModel):
    project: str
    report: SafeDiscoveryRetainedReport


class ExploratoryRecheckRequest(BaseModel):
    safety_policy_version: StrictInt | None = None
    project: str
    input_hashes: dict[str,str]
    rules_active_sha: str


class RuleRefinementRequest(BaseModel):
    compatible_block: bool = False  # UI requests a single integrated read-only analysis.
    strategy: Literal["correction", "generalization"] = "correction"
    mode: Literal["standard", "quick"] = "standard"
    objective: Literal["exact", "phoneme", "either"] = "exact"
    max_candidates: StrictInt | None = Field(default=500, ge=1, le=50000)
    max_context: StrictInt = Field(default=2, ge=1, le=4)
    max_replacements: StrictInt | None = Field(default=200, ge=1, le=2000)


class RefinementReplacement(BaseModel):
    line: StrictInt = Field(ge=1)
    original: str = Field(max_length=20000)
    replacement: str = Field(max_length=20000)
    kind: Literal['output','context','generalization']


class RefinementBatchRequest(BaseModel):
    project: str
    input_hashes: dict[str, str]
    replacements: list[RefinementReplacement] = Field(min_length=1,max_length=200)


class RefinementCompatibleRequest(BaseModel):
    project: str
    input_hashes: dict[str, str]
    replacements: list[RefinementReplacement] = Field(min_length=1,max_length=2000)


class RefinementBatchAction(BaseModel):
    project: str
    token: str
    allow_risk: bool = False


class LEASelection(BaseModel):
    strategy: Literal['discovery','migration']
    token: str
    words: list[str] = Field(min_length=1,max_length=4000)
    confirmation: str | None = None


class MaintenanceRequest(BaseModel):
    strategy: Literal['simplify','conflict'] = 'simplify'
    max_cycles: StrictInt | None = Field(default=10,ge=1,le=500)
    max_candidates: StrictInt | None = Field(default=500,ge=1,le=50000)
    max_risk_words: StrictInt = Field(default=5,ge=1,le=20)
    explore: bool = False
    safe_job: str | None = None


class ConflictResolutionRequest(BaseModel):
    mode: Literal["quick", "deep"] = "quick"
    max_candidates: StrictInt = Field(default=500, ge=1, le=2000)
    max_context: StrictInt = Field(default=3, ge=1, le=5)
    max_steps: StrictInt = Field(default=10, ge=1, le=30)


class UnusedRulesRequest(BaseModel):
    max_trials: StrictInt = Field(default=40, ge=1, le=100)


class RedundancyRequest(BaseModel):
    max_trials: StrictInt = Field(default=100, ge=1, le=1000)
    start_rank: StrictInt = Field(default=1, ge=1, le=100000)


class FileSave(BaseModel):
    content: str = Field(max_length=2_000_000)
    expected_sha: str


class PhonemeReplacePreview(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=1, max_length=64)
    project: str = Field(min_length=2, max_length=2048)


class PhonemeReplaceApply(PhonemeReplacePreview):
    expected_hashes: dict[str, str]


class CollectionBriefGenerate(BaseModel):
    project: str = Field(min_length=2, max_length=2048)


class NotesSave(BaseModel):
    content: str = Field(max_length=2_000_000)
    expected_sha: str
    project: str  # Prevent writing notes to a different project after a switch.


class EMAssistantApply(BaseModel):
    expected_config_sha: str = Field(min_length=64, max_length=64)
    expected_corpus_sha: str = Field(min_length=64, max_length=64)
    selected_operations: list[str] = Field(min_length=1, max_length=20)


class EMCAExperimentRequest(BaseModel):
    configurations: int = Field(default=0, ge=0, le=48)
    workers: int = Field(default=0, ge=0, le=8)
    validation_percent: int = Field(default=20, ge=10, le=40)
    max_iterations: int = Field(default=50, ge=5, le=100)
    seed: int = Field(default=42, ge=0, le=2147483647)


class EMCAExperimentApply(BaseModel):
    job_id: str
    candidate_id: int


class EMAssistantRestore(BaseModel):
    expected_config_sha: str = Field(min_length=64, max_length=64)


class ConfigUpdate(BaseModel):
    changes: dict[str, Any]
    expected_sha: str


class QuickCoveragePreview(BaseModel):
    graphemes: str = Field(min_length=1, max_length=80)
    position: Literal['ANYWHERE', 'INITIAL', 'MEDIAL', 'FINAL'] = 'ANYWHERE'
    min_words: int = Field(ge=1, le=10000)


# 057C: read-only preview followed by a separately confirmed, atomic tracked goal.
# These are the original stage-001 coverage-case fields, not a new DSL.
class AdvancedCoverageQuery(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    graphemes: str = Field(min_length=1, max_length=80)
    grapheme_position: Literal['ANYWHERE', 'INITIAL', 'MEDIAL', 'FINAL'] = 'ANYWHERE'
    phonemes: str = Field(default='*', max_length=120)
    phoneme_position: Literal['ANYWHERE', 'INITIAL', 'MEDIAL', 'FINAL'] = 'ANYWHERE'
    min_words: int = Field(ge=1, le=10000)
    examples: list[str] = Field(default_factory=list, max_length=30)
    request: str = Field(default='', max_length=500)


class AdvancedCoverageTrack(BaseModel):
    case: AdvancedCoverageQuery
    expected_config_sha: str
    expected_corpus_sha: str


class RuleProposal(BaseModel):
    instruction: str = Field(min_length=3, max_length=300)
    expected_sha: str | None = None


class RuleBatchProposal(BaseModel):
    instructions: list[str] = Field(min_length=1, max_length=50)
    expected_sha: str


class ExceptionRequest(BaseModel):
    word: str = Field(min_length=1, max_length=200)
    expected_sha: str | None = None


class ExceptionBatchRequest(BaseModel):
    # User-confirmed GOLD words only; bounds avoid a bulk accidental import.
    words: list[str] = Field(min_length=1, max_length=200)
    expected_sha: str | None = None
    expected_corpus_sha: str | None = None


class SingleWordRequest(BaseModel):
    word: str = Field(min_length=1, max_length=200)

class RenameRequest(BaseModel):
    new_name: str = Field(min_length=1, max_length=120)
    expected_sha: str


class ProjectPathRequest(BaseModel):
    project_cfg: str = Field(min_length=2, max_length=2048)


class ProjectRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    expected_project: str = Field(min_length=2, max_length=2048)


class NativeFileDialogRequest(BaseModel):
    mode: Literal['open', 'legacy', 'import', 'directory']
    initial_path: str | None = Field(default=None, max_length=2048)


class ProjectCreateRequest(BaseModel):
    # New GUI uses parent_directory + one project name. Legacy API clients
    # may still send the complete destination folder path.
    parent_directory: str | None = Field(default=None, max_length=2048)
    destination: str | None = Field(default=None, max_length=2048)
    name: str = Field(min_length=1, max_length=120)
    language: str = Field(default='', max_length=120)




class PartitionSetupRequest(BaseModel):
    method: Literal['split','import']
    train_percent: int = Field(default=80,ge=1,le=98)
    dev_percent: int = Field(default=10,ge=1,le=98)
    seed: int = Field(default=42,ge=0,le=2147483647)
    dev_text: str = Field(default='', max_length=2500000)
    test_text: str = Field(default='', max_length=2500000)
    token: str = ''
    confirmed: bool = False

class PartitionEvaluationRequest(BaseModel):
    target: Literal['dev','test']
    confirmed: bool = False
    expected_system: str | None = None

class PartitionRevealRequest(BaseModel):
    evaluation_id: str
    confirmed: bool = False

class WorkspaceUIRequest(BaseModel):
    project: str = Field(min_length=2, max_length=2048)
    tab: Literal['words', 'requests', 'mappings', 'evaluation', 'diagnostics', 'progress']
    file: Literal['rules', 'corpus', 'graphemes', 'phonemes', 'exceptions',
                  'project_cfg', 'corpus_cfg', 'em_cfg', 'g2p_cfg']
    editor_positions: dict[str, dict] | None = None
    editor_zoom: StrictInt | None = Field(default=None, ge=80, le=200)
