from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

from ..connectivity.engine import NetworkSummary
from ..layers.setup import DrawingSetup
from ..ifc.requirements import RequirementReport
from ..cad.scale import ScaleAssessment, ScaleConfirmation

Discipline = Literal['architecture','structure','hydraulic','fire']

class ValidationModel(BaseModel):
    model_config=ConfigDict(extra='forbid')

class ValidationThresholds(ValidationModel):
    min_import_coverage: float = Field(default=.85, ge=0, le=1)
    min_recognition_rate: float = Field(default=.45, ge=0, le=1)
    min_mean_confidence: float = Field(default=.70, ge=0, le=1)
    max_unsupported_rate: float = Field(default=.15, ge=0, le=1)
    require_ifc_export: bool = True
    require_network_for_mep: bool = True
    # Sem uma medida conferida por alguém, a conversão para antes de reconhecer qualquer peça.
    require_scale_confirmation: bool = True

class ValidationCase(ValidationModel):
    name: str
    discipline: Discipline
    source_path: str
    evidence_kind: Literal['fixture','public_sample','real_project'] = 'fixture'
    project_name: str | None = None
    expected_element_counts: dict[str,int] = Field(default_factory=dict)
    thresholds: ValidationThresholds = Field(default_factory=ValidationThresholds)
    resolve_xrefs: bool = True
    scale_confirmation: ScaleConfirmation | None = None
    setup: DrawingSetup | None = None
    ids_path: str | None = None

class StoreySummary(ValidationModel):
    name: str
    elevation_m: float
    elements: int = 0

class DisciplineValidationReport(ValidationModel):
    case_name: str
    discipline: Discipline
    source_path: str
    evidence_kind: Literal['fixture','public_sample','real_project']
    provider: str
    dwg_version: str | None = None
    import_coverage: float
    unsupported_rate: float
    converted_entities: int
    unsupported_entities: int
    canonical_entities: int
    recognized_source_entities: int
    eligible_source_entities: int | None = None
    ignored_source_entities: int = 0
    unclassified_eligible_count: int = 0
    unclassified_by_layer: dict[str,int] = Field(default_factory=dict)
    unmapped_by_layer: dict[str,int] = Field(default_factory=dict)
    layer_role_counts: dict[str,int] = Field(default_factory=dict)
    context_by_layer: dict[str,int] = Field(default_factory=dict)
    unknown_nonannotation_count: int = 0
    catalog_advisory_count: int = 0
    catalog_assigned_count: int = 0
    evidence_auto_create_count: int = 0
    evidence_candidate_count: int = 0
    evidence_rejected_count: int = 0
    z_direct_resolved_count: int = 0
    z_propagated_count: int = 0
    z_vertical_resolved_count: int = 0
    z_unresolved_count: int = 0
    z_conflicting_count: int = 0
    z_nonzero_element_count: int = 0
    architecture_stair_count: int = 0
    architecture_slab_count: int = 0
    architecture_wall_count: int = 0
    network_segmented_path_count: int = 0
    network_elbow_count: int = 0
    network_tee_count: int = 0
    network_cross_count: int = 0
    network_reducer_count: int = 0
    network_coupling_candidate_count: int = 0
    recognition_rate: float
    project_elements: int
    relevant_elements: int
    element_counts: dict[str,int] = Field(default_factory=dict)
    relevant_element_counts: dict[str,int] = Field(default_factory=dict)
    expected_element_counts: dict[str,int] = Field(default_factory=dict)
    expected_count_coverage: float | None = None
    mean_confidence: float
    low_confidence_count: int
    review_pending_count: int
    # Convertido é o que o programa fez; conferido é só o que uma pessoa marcou.
    human_reviewed_count: int = 0
    human_reviewed_rate: float = 0.0
    candidate_by_layer: dict[str,int] = Field(default_factory=dict)
    rejected_by_layer: dict[str,int] = Field(default_factory=dict)
    pipe_length_m: float = 0.0
    pipe_length_without_diameter_m: float = 0.0
    # Bitola que veio do trecho vizinho, pelo joelho, e não de um texto ao lado do tubo.
    pipe_length_diameter_inherited_m: float = 0.0
    pipes_without_diameter_by_layer: dict[str,int] = Field(default_factory=dict)
    networks: list[NetworkSummary] = Field(default_factory=list)
    scale: ScaleAssessment | None = None
    # Requisitos do cliente (IDS) ou os mínimos do programa. Não mudam o "passed": são lista de pendências.
    requirements: RequirementReport | None = None
    # Camadas e pavimentos confirmados na tela.
    setup_confirmed_by: str | None = None
    setup_layer_count: int = 0
    ignored_by_setup: int = 0
    outside_storeys: int = 0
    storeys: list[StoreySummary] = Field(default_factory=list)
    # O que veio do desenho além de linhas; zero em tudo indica a leitura simplificada do DWG.
    read_via_dxf: bool = False
    dimension_count: int = 0
    leader_count: int = 0
    block_attribute_count: int = 0
    network_count: int = 0
    xref_missing: list[str] = Field(default_factory=list)
    ifc_exported: bool = False
    ifc_sanity_passed: bool = False
    ifcopenshell_valid: bool | None = None
    ifcopenshell_issues: int = 0
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    passed: bool
    failed_criteria: list[str] = Field(default_factory=list)

class FederatedElementRef(ValidationModel):
    discipline: Discipline
    project_id: str
    element_id: str
    element_type: str
    storey_id: str | None = None
    bbox: tuple[float,float,float,float,float,float] | None = None

class CrossDisciplineClashCandidate(ValidationModel):
    left: FederatedElementRef
    right: FederatedElementRef
    overlap_volume: float = 0.0

class FederatedValidationSnapshot(ValidationModel):
    disciplines: list[Discipline]
    project_ids: dict[Discipline,str]
    element_counts: dict[Discipline,int]
    total_elements: int
    issue_targets: dict[Discipline,list[str]] = Field(default_factory=dict)
    network_counts: dict[Discipline,int] = Field(default_factory=dict)
    id_collisions: list[str] = Field(default_factory=list)
    cross_discipline_candidates: list[CrossDisciplineClashCandidate] = Field(default_factory=list)
    passed: bool
    warnings: list[str] = Field(default_factory=list)

class RealDWGValidationBatch(ValidationModel):
    reports: list[DisciplineValidationReport]
    federation: FederatedValidationSnapshot | None = None
    all_passed: bool
    production_evidence_eligible: bool
    blockers: list[str] = Field(default_factory=list)
    scale_pending: dict[str,ScaleAssessment] = Field(default_factory=dict)
