# MODULE CONTRACTS & DATA SCHEMAS

## 1. Shared Candidate Data Schema

The candidate schema is the foundational data model used across the backend, storage layer, REST APIs, and frontend. It explicitly accommodates multi-model provenance, deduplication, dual generation types, post-hoc property evaluations, and structural metrics.

```python
from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field

class ModelProvenanceRecord(BaseModel):
    """Detailed record of an individual generation event for a candidate."""
    model_name: Literal["proteinsolver", "proteinmpnn", "esmif1", "dgif_guided"]
    generation_type: Literal["ordinary", "dgif_guided"]
    raw_score: Optional[float] = Field(None, description="Native model score (e.g., negative log-likelihood or recovery score)")
    generation_parameters: Dict[str, Any] = Field(default_factory=dict, description="Temperature, sampling seed, guidance weights, etc.")
    timestamp: str

class PropertyPredictionMetrics(BaseModel):
    """Predicted biophysical properties evaluated post-generation."""
    thermostability_score: Optional[float] = Field(None, description="Predicted Tm (°C) or ΔΔG (kcal/mol)")
    thermostability_predictor: Optional[str] = Field(None, description="Name/version of the predictor used")
    solubility_score: Optional[float] = Field(None, description="Predicted solubility index [0.0 - 1.0]")
    solubility_predictor: Optional[str] = Field(None, description="Name/version of the predictor used")
    is_mock: bool = Field(False, description="True if output was produced by a mock provider")

class StructuralEvaluationMetrics(BaseModel):
    """Metrics comparing predicted structure against original target backbone."""
    aligned_rmsd: Optional[float] = Field(None, description="C-alpha RMSD in Angstroms after optimal structural alignment")
    tm_score: Optional[float] = Field(None, description="Template Modeling score [0.0 - 1.0]")
    mean_plddt: Optional[float] = Field(None, description="Global average predicted lDDT confidence [0 - 100]")
    alignment_length: Optional[int] = Field(None, description="Number of aligned residue pairs")
    is_mock: bool = Field(False, description="True if output was produced by a mock provider")

class CandidateRecord(BaseModel):
    """Unified candidate data contract representing an engineered protein variant."""
    candidate_id: str = Field(..., description="Unique deterministic identifier (e.g., hash or uuid)")
    sequence: str = Field(..., description="Canonical 20-letter amino acid sequence")
    sequence_length: int = Field(..., description="Length of sequence (must match target chain length)")
    source_models: List[str] = Field(..., description="List of models that generated this exact sequence (e.g., ['proteinmpnn', 'esmif1'])")
    generation_types: List[str] = Field(..., description="List of generation types: 'ordinary', 'dgif_guided', or both")
    generation_provenance: List[ModelProvenanceRecord] = Field(default_factory=list, description="Audit trail of all generation occurrences")
    model_scores: Dict[str, Optional[float]] = Field(default_factory=dict, description="Keyed map of model_name -> raw_score")
    
    # Validation flags
    validation_status: Literal["valid", "invalid", "pending"] = "pending"
    validation_error: Optional[str] = None
    duplicate_status: bool = Field(False, description="True if sequence was generated multiple times and deduplicated")
    occurrence_count: int = Field(1, description="Number of times this identical sequence was generated")
    
    # Property Predictions
    property_predictions: PropertyPredictionMetrics = Field(default_factory=PropertyPredictionMetrics)
    
    # Multi-Objective Optimization Status
    pareto_status: Literal["pareto_optimal", "dominated", "unranked"] = "unranked"
    pareto_rank: Optional[int] = None
    normalized_scores: Dict[str, float] = Field(default_factory=dict)
    
    # Structural Evaluation
    structure_prediction_status: Literal["not_submitted", "pending", "completed", "failed", "skipped"] = "not_submitted"
    predicted_structure_path: Optional[str] = Field(None, description="File path to predicted .pdb file")
    structural_metrics: StructuralEvaluationMetrics = Field(default_factory=StructuralEvaluationMetrics)
```

---

## 2. Module Interfaces & Contracts

### 2.1 Input Processing Module (`input_processing`)

```python
from abc import ABC, abstractmethod
import numpy as np

class BackboneCoordinates(BaseModel):
    N: List[List[float]]   # [L, 3]
    CA: List[List[float]]  # [L, 3]
    C: List[List[float]]   # [L, 3]
    O: List[List[float]]   # [L, 3]

class ParsedStructurePayload(BaseModel):
    structure_id: str
    selected_chain: str
    original_sequence: str
    sequence_length: int
    coordinates: BackboneCoordinates
    missing_residues: List[int]
    missing_atoms: Dict[int, List[str]]
    validation_passed: bool
    validation_messages: List[str]

class IPDBProcessor(ABC):
    @abstractmethod
    def parse_and_validate(self, pdb_file_path: str, chain_id: Optional[str] = None) -> ParsedStructurePayload:
        """Parses target PDB, selects designated chain, validates backbone continuity, and extracts coordinates."""
        pass
```

---

### 2.2 Ordinary Sequence Generation Modules (`sequence_generation`)

All ordinary generation adapters implement a uniform abstract base class:

```python
class GenerationRequest(BaseModel):
    parsed_structure: ParsedStructurePayload
    num_candidates: int = 10
    temperature: float = 0.2
    random_seed: Optional[int] = 42

class RawGeneratedSequence(BaseModel):
    sequence: str
    model_name: str
    raw_score: Optional[float]
    metadata: Dict[str, Any] = Field(default_factory=dict)

class IInverseFoldingModel(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str:
        """Returns unique identifier ('proteinsolver', 'proteinmpnn', 'esmif1')."""
        pass

    @abstractmethod
    def prepare_input(self, payload: ParsedStructurePayload) -> Any:
        """Transforms standard ParsedStructurePayload into model-specific input tensor representation."""
        pass

    @abstractmethod
    def generate(self, request: GenerationRequest) -> List[RawGeneratedSequence]:
        """Executes inference and returns candidate sequences with native scores."""
        pass
```

- **`ProteinSolverAdapter`**: Converts backbone coordinates to $C_\alpha$ distance contact graph (`torch_geometric.data.Data`). Runs graph convolution inference.
- **`ProteinMPNNAdapter`**: Extracts $k$-NN structural features, relative rotation matrices, and generates sequences using autoregressive sampling.
- **`ESMIF1Adapter`**: Builds invariant coordinate frames in $SE(3)$ and generates sequences conditioned on backbone coordinate tensors.

---

### 2.3 DGIF Guided Generation Module (`dgif_guided_generation`)

```python
class DGIFGuidanceConfig(BaseModel):
    thermostability_weight: float = 1.0
    solubility_weight: float = 1.0
    step_size: float = 0.1
    num_iterations: int = 1
    temperature: float = 0.2
    num_candidates: int = 10

class IDGIFDiscriminator(ABC):
    @abstractmethod
    def compute_gradient(self, hidden_state: Any) -> Any:
        """Calculates property gradient vector with respect to decoder hidden state: ∇_h L(h)."""
        pass

class IDGIFGenerator(ABC):
    @abstractmethod
    def generate_guided(
        self,
        payload: ParsedStructurePayload,
        config: DGIFGuidanceConfig
    ) -> List[RawGeneratedSequence]:
        """Executes autoregressive decoding with step-wise latent state adjustments."""
        pass
```

---

### 2.4 Sequence Validation & Deduplication (`sequence_validation`)

```python
class ISequenceValidator(ABC):
    @abstractmethod
    def validate_and_deduplicate(
        self,
        raw_candidates: List[RawGeneratedSequence],
        target_length: int
    ) -> List[CandidateRecord]:
        """
        Validates canonical 20-amino-acid alphabet and length.
        Deduplicates identical sequences while combining multi-model provenance.
        """
        pass
```

---

### 2.5 Post-Generation Property Prediction (`property_prediction`)

```python
class IPropertyPredictor(ABC):
    @property
    @abstractmethod
    def property_name(self) -> str:
        """Returns property name: 'thermostability' or 'solubility'."""
        pass

    @abstractmethod
    def predict_batch(self, sequences: List[str]) -> List[float]:
        """Evaluates batch of sequences and returns property scores."""
        pass
```

---

### 2.6 Multi-Objective Optimization (`multi_objective_optimization`)

```python
class IMultiObjectiveOptimizer(ABC):
    @abstractmethod
    def evaluate_pareto_front(
        self,
        candidates: List[CandidateRecord],
        objectives: List[str]  # e.g., ['thermostability_score', 'solubility_score']
    ) -> List[CandidateRecord]:
        """
        Calculates non-dominated sorting across normalized property metrics.
        Assigns pareto_status ('pareto_optimal', 'dominated') and pareto_rank.
        """
        pass
```

---

### 2.7 Structure Prediction & Evaluation (`structure_prediction` & `structure_evaluation`)

```python
class IStructurePredictor(ABC):
    @abstractmethod
    def predict_structure(self, candidate_id: str, sequence: str) -> str:
        """Runs structure prediction (AlphaFold2/ESMFold) and returns path to output .pdb file."""
        pass

class IStructureEvaluator(ABC):
    @abstractmethod
    def evaluate_compatibility(
        self,
        target_pdb_path: str,
        target_chain: str,
        predicted_pdb_path: str
    ) -> StructuralEvaluationMetrics:
        """
        Performs sequence/structure alignment, calculates aligned RMSD and TM-score.
        """
        pass
```
