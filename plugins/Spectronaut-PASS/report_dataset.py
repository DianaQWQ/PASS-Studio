"""Common input for report statistics and rendering. Linear intensities, NaN for missing."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class ReportDataset:
    source_path: str
    source_kind: str
    project_name: str
    run_uuid: str
    workflow_name: str
    species: dict[str, Any]
    protein_group_ids: list[str]
    accessions: list[str]
    primary_accessions: list[str]
    protein_names: list[str]
    gene_ids: list[str]
    primary_genes: list[str]
    descriptions: list[str]
    is_contaminant: list[bool]
    is_irt: list[bool]
    is_decoy: list[bool]
    raw_sample_columns: list[str]
    sample_names: list[str]
    suggested_groups: list[str]
    matrix: np.ndarray  # shape (n_proteins, n_samples), float64, NaN for missing
    analysis_overview: dict[str, str] = field(default_factory=dict)
    experiment_setup: dict[str, Any] = field(default_factory=dict)
    analysis_log_info: dict[str, Any] = field(default_factory=dict)
    export_params: dict[str, Any] = field(default_factory=dict)
    run_identifications: list[dict[str, str]] = field(default_factory=list)
    condition_setup: list[dict[str, str]] = field(default_factory=list)
    upstream_audit: dict[str, Any] = field(default_factory=dict)
    parquet_inventory: list[dict[str, Any]] = field(default_factory=list)
    diann_input_tables: dict[str, dict[str, str]] = field(default_factory=dict)
