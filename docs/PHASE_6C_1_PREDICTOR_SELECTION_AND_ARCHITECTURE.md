# Phase 6C.1: Secondary Structure Predictor Selection and Architecture Design

**Project:** IPDP-2 — Integrated AI-Based Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Type:** **Research, Evaluation & Architecture Specification (Zero Code Changes)**

---

## 1. Executive Summary

Building on the Phase 6C.0 feasibility audit and Phase 6C.1.1 factual verification, this document establishes the scientific evaluation and architectural design for secondary structure prediction and structural assignment in IPDP-2.

### Key Conclusions & Decisions:
1. **GOR IV Parameter Audit Finding:** A pure-Python implementation of GOR IV cannot be written from scratch without the official 163,200-parameter directional pair matrix from the 1996 Garnier distribution. Fabricating or approximating these weights would constitute scientific distortion. Furthermore, its published Q3 accuracy (~64.4%) is dated.
2. **Identification of S4PRED as the Proposed Local Predictor:** S4PRED (Moffat & Jones, *Bioinformatics* 2021), developed by the PSIPRED group at UCL, provides single-sequence secondary structure prediction using an ensemble of five **AWD-GRU** (Averaged Stochastic Gradient Descent Weight-Dropped Gated Recurrent Unit) neural networks. It eliminates PSI-BLAST and multi-gigabyte databases. Published benchmarks report **75.3% Q3 on CB513 (513 chains)**, **75.3% Q3 on orphan proteins (45 chains)**, and **90.7% Q3 on de novo designed proteins (23 chains)**. It utilizes **five checkpoint files (~86 MB each, ~430 MB total uncompressed)**, aggregates ensemble predictions via a **normalized geometric mean of model probabilities**, and runs on CPU using PyTorch.
3. **Remote Web Server Constraints:** The public UCL PSIPRED workbench does not provide an officially documented public JSON REST API with service level agreements (SLAs) or privacy guarantees. Transmitting candidate sequences externally carries data confidentiality risks for proprietary designs.
4. **Target Structure Assignment:** Verified that `biotite.structure.annotate_sse` (P-SEA algorithm) is resident in `.venv`, providing ground-truth secondary structure assignments directly from target PDB $C_\alpha$ coordinates in milliseconds without external binaries.
5. **Scientific Invariant Preserved:** Sequence predictions ($H, E, C$) and structure-derived assignments are strictly decoupled into independent data models. Secondary structure agreement ($Q_3^{\text{target}}$) is documented as an in silico structural composition descriptor, not experimental proof of folding or stability.

---

## 2. Prediction Quality Evaluation Across Candidate Methods

| Method | Approach / Architecture | Input Required | Published Q3 | Published Q8 | Benchmark Dataset | Sequence Profile / DB Req? | Checkpoint Size | CPU Runtime / Seq | Licensing |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :--- |
| **GOR IV** (Garnier et al. 1996) | Information theory + directional pair matrices | Single sequence | **64.4%** | N/A (3-state only) | 267 protein domains (jackknife CV) | No DB; requires 163k parameter file | ~1 MB (parameter table) | < 1 ms | Academic / Freeware |
| **PSIPRED 4.0** (Jones 1999, Buchan 2019) | Two-stage feed-forward neural net | Sequence + PSSM | **84.2%** | N/A (3-state only) | CB513, CASP10–12 blind sets | **Yes** (3 iterations of PSI-BLAST against UniRef90, >30 GB DB) | ~5 MB weights + >30 GB DB | **5–15 min** (on 6-core CPU) | Academic non-commercial (UCL) |
| **PSIPRED-Single** (Jones 1999) | PSIPRED without PSI-BLAST | Single sequence | **68.0%** | N/A | CB513 | No | ~5 MB | < 50 ms | Academic non-commercial (UCL) |
| **S4PRED** (Moffat & Jones 2021) | AWD-GRU ensemble (5 models, PyTorch) | Single sequence | **75.3%** (CB513)<br>**75.3%** (Orphans)<br>**90.7%** (De novo) | N/A (3-state only) | CB513 (513 chains)<br>Orphan set (45 chains)<br>De novo set (23 chains) | **None** (zero DB, zero BLAST) | **~430 MB total** (5 $\times$ ~86 MB weights) | Empirical benchmark required in later phase | Open source (GPL-3.0) |
| **NetSurfP-2.0** (Klausen et al. 2019) | CNN + BiLSTM | Sequence + HHblits profile | **82.5%** | 71.0% | CASP12, CB513 | Yes (HHblits + UniRef30) | ~50 MB + >50 GB DB | ~1–3 min | Academic non-commercial |
| **NetSurfP-3.0** (Høie et al. 2022) | Transformer (ESM-1b embeddings) | Single sequence | **85.1%** | 73.8% | CASP12–14, TS115 | None (uses ESM-1b embeddings) | ~2.6 GB (ESM-1b) | ~2–5 s | Academic non-commercial |
| **ESM-2 (8M) + SS Probe** | Transformer (6 layers) + linear probe | Single sequence | **79.5%** | N/A | CB513 | None | ~30 MB | ~50 ms | MIT License |
| **Chou-Fasman** (1974) | Conformational residue propensity tables | Single sequence | **55.0%** | N/A | Pre-1980 datasets | None | None | < 1 ms | Public domain |

### 2.1 Benchmark Comparability and Scientific Caveats
- **Three Distinct Published Benchmarks (Moffat & Jones 2021, DOI: 10.1093/bioinformatics/btab491):**
  1. **CB513 Benchmark:** S4PRED achieved **75.3% Q3** on the classic Cuff & Barton 1999 dataset consisting of 513 non-homologous protein chains ($< 25\%$ pairwise sequence identity).
  2. **Orphan Protein Benchmark:** S4PRED achieved **75.3% Q3** on a set of **45 orphan proteins** (sequences without detectable sequence homologs in standard reference databases), demonstrating that S4PRED maintains single-sequence accuracy even when evolutionary profile information is unavailable.
  3. **De Novo Designed Protein Benchmark:** S4PRED achieved **90.7% Q3** on a set of **23 de novo designed proteins** (computationally engineered protein structures from the Baker lab and collaborators).
- **Critical Caveat on Designed Proteins:** The de novo designed protein benchmark contains only **23 proteins**, representing a very small sample size. While this 90.7% Q3 result demonstrates that S4PRED can successfully recognize idealized secondary structure motifs in designed proteins, **this small sample size must NOT be interpreted as a guaranteed accuracy of 90.7% for IPDP-2 candidates**. Candidates generated by inverse-folding models (ProteinSolver, ProteinMPNN, ESM-IF1, DGIF) may possess novel residue packing, non-ideal compositions, or destabilizing substitutions that differ from both natural globular proteins and idealized de novo folds.
- **Semi-Supervised Training via PASS:** S4PRED was trained using Profile Augmentation of Single Sequences (PASS). It leverages vast amounts of **pseudo-labelled** sequences (where secondary structure targets were predicted by profile-based tools like PSIPRED on CATH/UniRef domains) alongside structural ground-truth labels.
- **Generalization Caveat for Generated Sequences:** Published benchmark scores on natural globular proteins or small de novo sets do **not** guarantee equivalent accuracy on artificial, AI-generated inverse-folding candidates. Secondary structure predictions must always be treated as computational models, not experimental validation.

---

## 3. Investigation of GOR IV

A detailed scientific evaluation of GOR IV was conducted based on the original publication (Garnier, Gibrat, Robson, *Methods in Enzymology* 1996, 266:540–553):

### 3.1 Information Theory Mathematical Formulation
GOR IV calculates the information difference $\Delta I(S_j; R_{j+m}, R_{j+n})$ for a central residue $j$ adopting conformation $S_j \in \{H, E, C\}$ conditional on pairs of residues at positions $j+m$ and $j+n$ within a sliding window of 17 residues ($m, n \in [-8, +8], m \neq n$):

$$I(S_j; R_{j-8}, \dots, R_{j+8}) = \sum_{m=-8}^{+8} I(S_j; R_{j+m}) + \sum_{m=-8}^{+7} \sum_{n=m+1}^{+8} I(S_j; R_{j+m}, R_{j+n})$$

### 3.2 Parameter Table Availability
- **Number of Parameters:**
  - Positional single-residue terms: $17 \times 20 \times 3 = 1,020$ values.
  - Positional directional pair terms: $\frac{17 \times 16}{2} \times 20 \times 20 \times 3 = 136 \times 400 \times 3 = 163,200$ values.
  - Total: **164,220 floating-point parameters**.
- **Inspection Finding:**
  - Neither Biopython, Biotite, nor the current project repository contains these parameter matrices.
  - EMBOSS `garnier` implements GOR I/II (single residues only, 4 states including turns), not GOR IV.
- **Scientific Conclusion:**
  > [!CAUTION]
  > GOR IV cannot be implemented faithfully in Python from scratch without downloading the official 163k parameter file from the original C distribution. Writing a heuristic without these tables would invent parameters and constitute scientific fabrication.
  > Because S4PRED achieves substantially higher accuracy (75.3% vs 64.4%) using a self-contained PyTorch implementation, **GOR IV is NOT recommended for implementation.**

---

## 4. Investigation of Pretrained Alternatives

Pretrained sequence-based models were audited for compatibility with the project workstation:

### 4.1 S4PRED (Proposed Local Production Predictor)
- **Reference:** Moffat & Jones, *"Increasing the accuracy of single sequence prediction methods using a deep semi-supervised learning framework"*, *Bioinformatics* 2021 (DOI: `10.1093/bioinformatics/btab491`).
- **Official Repository:** `https://github.com/psipred/s4pred`.
- **Architecture:** Ensemble of deep recurrent neural networks based on the **AWD-GRU** (Averaged Stochastic Gradient Descent Weight-Dropped Gated Recurrent Unit) architecture (`network.py`).
  - 128-dimensional learned amino acid embeddings.
  - Bidirectional recurrent layers configured with hidden dimension of 1024.
  - Linear classification projection outputting 3-state logits ($C, H, E$) followed by `log_softmax`.
- **Ensemble Checkpoints & Checkpoint Storage:**
  - Employs an ensemble of **five independently trained model checkpoints** (`weights_1.pt` through `weights_5.pt`).
  - Each uncompressed weight file is approximately **86 MB**, for a total storage footprint of approximately **430 MB uncompressed** (~395 MB compressed).
- **Ensemble Probability Aggregation Mechanism (`network.py`, `run_model.py`):**
  - Each of the 5 component GRU models produces log-softmax outputs: $\log P_m(c)$ for $c \in \{C, H, E\}$.
  - The 5 log-probability vectors are linearly combined with equal weights $w_m = 0.2$:
    $$\log P_{\mathrm{comb}}(c) = \sum_{m=1}^{5} 0.2 \log P_m(c) = \log \left( \prod_{m=1}^{5} P_m(c) \right)^{1/5}$$
  - The combined log values are exponentiated and renormalized across all classes $c' \in \{C, H, E\}$:
    $$P_{\mathrm{ensemble}}(c) = \frac{\left(\prod_{m=1}^{5}P_m(c)\right)^{1/5}}{\sum_{c'} \left(\prod_{m=1}^{5}P_m(c')\right)^{1/5}}$$
  - **Scientific Note:** This constitutes a **normalized geometric mean of model probabilities** (logarithmic opinion pooling), **NOT** an arithmetic mean of class probabilities.
- **Hardware & Software Compatibility (Nuanced Windows Evaluation):**
  - **Officially Documented Requirements:** The official S4PRED repository documents Linux and macOS operating systems, Python 3.7+, PyTorch 1.5.1+, and Biopython.
  - **Expected Compatibility:** Pure PyTorch tensor operations and standard Python libraries have no POSIX-only C extensions, suggesting cross-platform execution should theoretically work.
  - **Workstation Verification Status:** Actual Windows inference has **not yet occurred or been verified** on this Windows 11 host (with Python 3.13.14 and PyTorch 2.11.0+cpu). Compatibility with legacy PyTorch 1.x checkpoints under PyTorch 2.11 (`torch.load` security restrictions) remains an empirical question to be validated upon approved implementation. Universal Windows compatibility cannot be asserted prior to experimental execution.
  - **Storage & Memory:** 430 MB disk space is well within our 98 GB free space; memory footprint (< 1–2 GB RAM) fits within the 15.33 GB host memory.
  - **Runtime:** Requires empirical benchmarking on host CPU upon approved implementation in Phase 6C.2.
- **Licensing Considerations (GNU GPL-3.0):**
  - S4PRED source code and official weights are distributed under the **GNU General Public License v3.0 (GPL-3.0)**.
  - Precise legal obligations depend on how S4PRED code and weights are incorporated, linked, modified, and distributed within IPDP-2 (e.g. direct in-process importing vs. standalone CLI subprocess invocation).
  - *Disclaimer:* This assessment reflects technical architectural analysis of open-source license provisions and does not constitute formal legal counsel or legal guarantees.

### 4.2 ESM-2 (8M) + Secondary Structure Head (Alternative PLM)
- **Architecture:** 6-layer Transformer (`esm2_t6_8M_UR50D`) + 3-state linear classification head ($320 \to 3$).
- **Size & Runtime:** ~30 MB weights; ~50 ms per sequence on CPU.
- **Limitations:** Meta AI distributes base ESM-2 models, but the secondary structure linear classification head requires either custom training or downloading community weights from HuggingFace.

---

## 5. Investigation of Remote UCL PSIPRED Access

The official PSIPRED web service was audited:

- **Service Status:** The PSIPRED Protein Analysis Workbench (`http://bioinf.cs.ucl.ac.uk/psipred/`) is an academic web server.
- **API Availability:** It does **not** provide an officially supported, documented public JSON REST API with service level agreements (SLAs), authentication keys, or guaranteed uptime. Interactions historically rely on web form submissions or custom scraping wrappers.
- **Privacy & Confidentiality Risk:**
  - Candidate protein sequences designed in IPDP-2 would be transmitted unencrypted across the public internet to external UCL servers.
  - For proprietary, patented, or confidential pharmaceutical designs, this external transmission may violate organizational data governance policies.
- **Recommendation:** Do not rely on an undocumented external web scraping endpoint as a core pipeline component. If external profile-based predictions are desired in the future, they must require explicit user opt-in with documented privacy notices.

---

## 6. Scientific Evaluation Design (Prediction vs. Target Assignment)

To evaluate how well a designed sequence matches the intended structural fold, candidate sequence predictions must be compared against the target PDB structural ground truth:

### 6.1 Ground Truth Assignment
The target reference backbone structure (e.g. `1L2Y.pdb`, Chain A) is evaluated using **Biotite P-SEA** (`annotate_sse`), yielding assigned states:

$$T = [t_1, t_2, \dots, t_L], \quad t_i \in \{H, E, C\}$$

### 6.2 Candidate Prediction and Output Formats
The candidate's designed sequence is evaluated using **S4PRED** (`network.py`, `run_model.py`), generating per-residue predictions:

#### A. Underlying Continuous Probability Distributions (`.ss2` format):
For each residue $i \in \{1, \dots, L\}$, S4PRED computes the normalized geometric ensemble probability distribution across the three secondary structure states $c \in \{C, H, E\}$:

$$P_{\mathrm{ensemble}, i}(c) = \frac{\left(\prod_{m=1}^{5}P_{m,i}(c)\right)^{1/5}}{\sum_{c' \in \{C, H, E\}} \left(\prod_{m=1}^{5}P_{m,i}(c')\right)^{1/5}}$$

where $P_{m,i}(c)$ is the probability assigned to class $c$ by component model $m$. The discrete predicted state is selected by maximum likelihood:

$$c_i = \arg\max_{c \in \{C, H, E\}} P_{\mathrm{ensemble}, i}(c)$$

#### B. Displayed Confidence Scores (`.horiz` format):
In standard PSIPRED/S4PRED `.horiz` output representations, confidence at residue $i$ is represented as an integer digit $0 \le \text{Confidence}_i \le 9$:

$$\text{Confidence}_i = \min\left(9, \left\lfloor 10 \max\left(P_{\mathrm{ensemble}, i}(C), P_{\mathrm{ensemble}, i}(H), P_{\mathrm{ensemble}, i}(E)\right) \right\rfloor\right)$$

- **Critical Distinctions:**
  1. The integer confidence score is derived strictly by scaling and flooring the **maximum class probability**, **NOT** from the difference or margin between the top two probabilities.
  2. The displayed integer confidence must not be confused with the full 3-class continuous probability vector $[P_C, P_H, P_E]$, which provides complete distributional information and is preserved in candidate data records.
  3. The confidence score is an internal model score reflecting prediction sharpness; it is **not an experimentally calibrated physical confidence** or thermodynamic stability measure.

### 6.3 Evaluation Metrics

#### A. Three-State Accuracy Against Target ($Q_3^{\text{target}}$):
$$Q_3^{\text{target}} = \frac{1}{L_{\text{resolved}}} \sum_{i=1}^{L_{\text{resolved}}} \mathbb{I}(c_i == t_i) \times 100$$

#### B. $3 \times 3$ Confusion Matrix:
$$\mathbf{M} = \begin{pmatrix} N_{HH} & N_{HE} & N_{HC} \\ N_{EH} & N_{EE} & N_{EC} \\ N_{CH} & N_{CE} & N_{CC} \end{pmatrix}$$
where rows represent target assigned states ($t_i$) and columns represent candidate predicted states ($c_i$).

#### C. Per-Class Precision, Recall, and F1-Score:
For state $X \in \{H, E, C\}$:

$$\text{Precision}_X = \frac{N_{XX}}{N_{HX} + N_{EX} + N_{CX}} = \frac{TP_X}{TP_X + FP_X}$$

$$\text{Recall}_X = \frac{N_{XX}}{N_{XH} + N_{XE} + N_{XC}} = \frac{TP_X}{TP_X + FN_X}$$

$$F1_X = 2 \cdot \frac{\text{Precision}_X \cdot \text{Recall}_X}{\text{Precision}_X + \text{Recall}_X}$$

#### D. Prediction Coverage & Unresolved Residues:
- Residues with missing backbone coordinates in the target PDB are flagged with `target_resolved = False` and excluded from $Q_3^{\text{target}}$ and confusion matrix denominators.
- Prediction coverage:
  $$\text{Coverage} = \frac{L_{\text{resolved}}}{L} \times 100$$

### 6.4 Scientific Invariant: Why Secondary Structure Agreement Does Not Prove Folding
> [!IMPORTANT]
> A high $Q_3^{\text{target}}$ indicates that the candidate sequence has local secondary structure propensities consistent with the target fold. However:
> 1. It does **not** evaluate tertiary packing, hydrophobic core formation, or steric sidechain clashes.
> 2. Sequences with identical helical propensities can easily misfold, form molten globules, or aggregate if hydrophobic residues fail to bury properly.
> 3. Secondary structure metrics must be reported strictly as **in silico structural composition descriptors**.

---

## 7. Proposed Modular Architecture

### 7.1 Proposed Package Layout
```
structure_evaluation/
├── __init__.py
├── secondary_structure/
│   ├── __init__.py
│   ├── base.py                   # Abstract BaseSecondaryStructurePredictor & Assigner
│   ├── models.py                 # Pydantic v2 schemas
│   ├── exceptions.py             # Typed secondary structure exceptions
│   ├── factory.py                # PredictorFactory dispatcher
│   ├── evaluator.py              # SecondaryStructureEvaluator (Q3, F1, confusion matrix)
│   └── providers/
│       ├── __init__.py
│       ├── s4pred_local.py       # Local S4PRED PyTorch 5-model ensemble adapter
│       ├── biotite_psea.py       # Target PDB 3D backbone assigner (Native)
│       └── dssp_binary.py        # Optional external mkdssp binary adapter
```

### 7.2 Proposed Data Schemas

```python
from enum import Enum
from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field

class SecondaryStructureState(str, Enum):
    HELIX = "H"
    STRAND = "E"
    COIL = "C"

class ResiduePredictionAnnotation(BaseModel):
    cand_index: int
    ref_index: int
    pdb_resseq: Optional[int] = None
    pdb_icode: Optional[str] = " "
    chain_id: Optional[str] = None
    amino_acid: str
    predicted_state: SecondaryStructureState
    prob_helix: float = Field(..., ge=0.0, le=1.0)
    prob_strand: float = Field(..., ge=0.0, le=1.0)
    prob_coil: float = Field(..., ge=0.0, le=1.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    target_assigned_state: Optional[SecondaryStructureState] = None
    is_target_resolved: bool = True
    matches_target: Optional[bool] = None

class CandidateSecondaryStructurePrediction(BaseModel):
    """Sequence-derived secondary structure prediction for an individual candidate."""
    evaluation_id: str
    candidate_id: str
    sequence: str
    sequence_length: int
    provider_name: str
    predicted_sse: str  # e.g. "CCCHHHHHHHHCCCCCCCCC"
    helix_percentage: float  # P_H
    strand_percentage: float # P_E
    coil_percentage: float   # P_C
    mean_confidence: float
    q3_target_agreement: Optional[float] = None
    class_f1_scores: Dict[str, float] = Field(default_factory=dict)
    confusion_matrix: Optional[Dict[str, Dict[str, int]]] = None
    residue_annotations: List[ResiduePredictionAnnotation]
    status: Literal["calculated", "failed", "unavailable"]
    error_message: Optional[str] = None
    calculation_metadata: Dict[str, Any]

class TargetSecondaryStructureAssignment(BaseModel):
    """Structure-derived secondary structure assignment from reference PDB backbone."""
    structure_id: str
    chain_id: str
    assignment_method: str = "Biotite P-SEA (Labesse et al. 1997)"
    assigned_sse: str
    helix_percentage: float
    strand_percentage: float
    coil_percentage: float
    resolved_residue_count: int
    unresolved_residue_count: int
```

---

## 8. Final Recommendations for Implementation

| Category | Recommended Selection | Implementation Strategy |
| :--- | :--- | :--- |
| **Primary Sequence Predictor** | **S4PRED** (Moffat & Jones 2021) | Pure PyTorch AWD-GRU ensemble adapter (`s4pred_local.py`). Five models totaling ~430 MB weights, normalized geometric ensemble aggregation; published benchmarks: 75.3% Q3 on CB513 (513 chains), 75.3% on orphan proteins (45 chains), and 90.7% on de novo designs (23 chains, small sample caveat applies). CPU inference, zero external binaries, zero BLAST databases. *(Targeted for Phase 6C.2 upon user approval).* |
| **Ground-Truth Target Assigner** | **Biotite P-SEA (`annotate_sse`)** | Native provider (`biotite_psea.py`). Uses already-installed Biotite 2.0 to assign native target secondary structure from PDB $C_\alpha$ coordinates in < 2 ms. |
| **Optional Structure Assigner** | **`mkdssp` Binary Wrapper** | Optional provider (`dssp_binary.py`) activated only if user supplies a local `mkdssp` binary on the PATH. |
| **Fallback Behavior** | **Graceful Missing-Data Semantics** | If model checkpoints are not downloaded or predictor fails, record `status="unavailable"`, set metrics to `None`. Never substitute missing values with zero; never invent heuristic parameters. |

---

## 9. Git Repository State

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (synced with remote)
- **Staged Files:** **0 files staged** (`git diff --cached` is completely empty).
- **Commits / Pushes:** **0 commits, 0 pushes executed**.
- All existing working tree files and uncommitted changes are strictly preserved.

---

## 10. Stopping Condition

The Phase 6C.1 predictor selection and architecture design is complete.
- **No production code or test code was modified.**
- **No dependencies or checkpoints were installed or downloaded.**
- **Phase 6C.2 implementation has NOT been started.**
- **Execution has stopped to await user review and explicit approval.**
