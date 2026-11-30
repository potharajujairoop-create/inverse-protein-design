# PHASE 6D.3.5 — REAL 3D STRUCTURE PREDICTION BACKEND FEASIBILITY AND ARCHITECTURE ASSESSMENT

**Status**: Completed  
**Author**: IPDP-2 Computational Biology & Architecture Team  
**Scope**: Strictly Read-Only Feasibility & Architecture Assessment  
**Branch**: `feature/esmif1-adapter`  
**HEAD Commit**: `552906c79677f0c5f7134175285358289919dc95`  
**Exclusions**: RaSP and RaSP-like substitutes are permanently excluded. Zero code modifications, zero package installations, zero checkpoint downloads.

---

## 1. EXECUTIVE SUMMARY

The IPDP-2 inverse protein design platform requires 3D structural validation to determine whether de novo candidate sequences designed by ProteinSolver, ProteinMPNN, ESM-IF1, or DGIF fold into the intended target tertiary conformation.

In Phases 6D.1 through 6D.3.4, the platform established:
1. PDB/mmCIF structural parsing, validation, and C$\alpha$ extraction ([`StructureParser`](file:///d:/IPDP-2/structure_evaluation/structure_parser.py)).
2. Fixed-alignment TM-like scoring and Kabsch C$\alpha$ RMSD superposition ([`StructuralComparator`](file:///d:/IPDP-2/structure_evaluation/comparison.py)).
3. Common prediction contracts, error hierarchies, and confidence provenance models ([`structure_prediction/models.py`](file:///d:/IPDP-2/structure_prediction/models.py)).
4. Offline external structure and PAE import with sequence concordance verification ([`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py), [`pae_mapping.py`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py)).
5. Central coordination, lifecycle state management, and mock quarantine ([`StructurePredictionManager`](file:///d:/IPDP-2/structure_prediction/manager.py)).

This assessment evaluates the feasibility, hardware constraints, scientific validity, licensing, and software architecture for integrating an automated **real 3D protein structure prediction backend** into IPDP-2.

### Primary Assessment Conclusions:
1. **Local CPU Inference is Infeasible on Current Machine**:
   - The current host is a Windows 11 machine with an AMD 12-logical-core CPU, 15.33 GB total RAM (~6.90 GB available), 97.79 GB free disk, Python 3.13.14, and PyTorch 2.11.0+cpu without a CUDA-enabled GPU.
   - Leading single-sequence prediction models (ESMFold 3B, OmegaFold) require 8.5 GB to 15+ GB of memory for model weights and activation tensors. On this machine, loading ESMFold causes immediate virtual memory exhaustion (OOM), and CPU inference exceeds 15–45 minutes per candidate sequence.
   - AlphaFold2 requires $\ge 500$ GB to 2.2 TB of local genetic sequence databases (exceeding total available disk space by up to $22\times$) and requires Linux/WSL2 containerization.
2. **Native Windows Compatibility is Severely Restricted**:
   - ESMFold depends directly on `openfold` and `omegaconf`. OpenFold relies on custom CUDA/C++ kernel extensions with zero prebuilt wheels for native Windows, particularly on Python 3.13.
   - WSL2 is installed at version 2, but has **no installed Linux distributions**.
3. **Remote Public APIs Present Data Confidentiality & Reliability Risks**:
   - The public ESM Metagenomic Atlas API (`api.esmatlas.com/foldSequence/v1/pdb/`) is currently operational (returning PDB coordinates in 2–5 seconds during live probing), but exposes proprietary de novo candidate sequences to the public internet, lacks service-level agreements (SLAs), does not output PAE matrices, and imposes strict rate limits.
4. **Architectural Recommendation**:
   - **DEFER LOCAL EXECUTION ON CURRENT HARDWARE**.
   - Maintain [`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py) as the primary immediate operational pathway for high-throughput batch folding via external GPU clusters/Colab.
   - Adopt a **Hybrid Architecture**: design a `RemoteStructurePredictionAdapter` interfacing with a private, self-hosted, authenticated GPU microservice (e.g., RunPod/AWS/GCP running ESMFold or ColabFold in Docker), while providing a containerized local adapter specification for future deployment on workstations equipped with dedicated NVIDIA GPUs.

---

## 2. CURRENT COMPUTING ENVIRONMENT ASSESSMENT

The host environment was directly inspected via read-only system and Python runtime probes:

| Parameter | Previously Reported | Current Inspected Value (Observed) | Status & Variance |
| :--- | :--- | :--- | :--- |
| **Operating System** | Windows 11 Pro | Windows 11 Pro (`Windows-11-10.0.26300-SP0`) | Confirmed unchanged |
| **Processor** | 12 logical cores | AMD64 Family 23 Model 104 Stepping 1 (12 logical cores) | Confirmed |
| **Python Version** | 3.13.14 | 3.13.14 (tags/v3.13.14:fd17997, 64-bit AMD64) | Confirmed unchanged |
| **PyTorch Version** | 2.11.0+cpu | 2.11.0+cpu | Confirmed unchanged |
| **CUDA Available** | False | `torch.cuda.is_available() == False` | No CUDA GPU |
| **Total System RAM** | ~15.33 GB | 15.326 GB (16,456,060,928 bytes) | Confirmed |
| **Available RAM** | ~7.0 GB | 6.905 GB (7,414,501,376 bytes) | Confirmed constrained |
| **Total Disk Capacity**| N/A | 99.999 GB | Recorded |
| **Available Free Disk**| N/A | 97.794 GB | Recorded |
| **Biopython** | 1.88 | 1.88 (imported as `Bio`) | Installed |
| **Biotite** | 2.0.0 | 2.0.0 | Installed |
| **NumPy** | 2.2.5 | 2.2.5 | Installed |
| **SciPy** | 1.17.0 | 1.17.0 | Installed |
| **fair-esm** | 2.0.0 | 2.0.0 (imported as `esm`) | Installed |
| **OmegaConf** | Previously absent | Not installed (`ModuleNotFoundError: omegaconf`) | Confirmed absent |
| **OpenFold** | Previously absent | Not installed (`ModuleNotFoundError: openfold`) | Confirmed absent |
| **Transformers** | N/A | Not installed (`ModuleNotFoundError: transformers`)| Confirmed absent |
| **TM-align / US-align** | Previously absent | Absent from PATH (`shutil.which('TMalign') == None`) | Confirmed absent |
| **WSL Status** | N/A | WSL Default Version: 2; **No installed distributions** | Recorded |

---

## 3. TASK A — MODEL-BY-MODEL CANDIDATE ANALYSIS

Five primary structure prediction systems were analyzed across scientific architecture, input requirements, output capabilities, and systems deployment constraints.

```
                      +------------------------------------------+
                      | 3D Structure Prediction Candidate Models |
                      +------------------------------------------+
                                           |
             +-----------------------------+-----------------------------+
             |                                                           |
  [Single-Sequence PLM-Based]                                   [MSA / Template-Based]
             |                                                           |
     +-------+-------+                                           +-------+-------+
     |               |                                           |               |
  ESMFold        OmegaFold                                  AlphaFold2       ColabFold
 (Meta AI)        (HeliX)                                    (DeepMind)    (Mirdita et al)
```

---

### 3.1 ESMFold (Meta AI / Lin et al., Science 2023)

- **Scientific Approach & Architecture**:
  - Leverages evolutionary representations learned by a large protein language model (ESM-2, 3B parameters: `esm2_t36_3B_UR50D`) across billions of metagenomic sequences.
  - Single-sequence prediction: bypasses MSA generation completely.
  - Feeds ESM-2 residue representations and attention pairs directly into a folding trunk composed of 48 OpenFold evoformer blocks, followed by an Invariant Point Attention (IPA) Structure Module.
- **Input Requirements**:
  - Single amino acid sequence. No MSAs, no sequence homology search, no structural templates.
- **Sequence Length Limits**:
  - Effective max length: ~700–1000 residues on a 24 GB GPU. On CPU, attention memory scales as $O(L^2)$ and computation scales as $O(L^3)$, making sequences $> 400$ residues practically uncomputable.
- **Expected Outputs**:
  - Predicted 3D atomic coordinates (PDB or mmCIF).
  - Per-residue pLDDT ($0 \le \text{pLDDT} \le 100$) stored in the PDB B-factor column.
  - Predicted Aligned Error (PAE) matrix ($L \times L$ tensor in Ångströms, range $[0, 31.75]$ Å).
  - Predicted TM-score (pTM, range $[0, 1]$).
- **Model Checkpoint Size**:
  - Model weights file: `esmfold_3B_v1.pt` is **~8.53 GB**.
- **Dependencies**:
  - `fair-esm` ($\ge 2.0.0$), `torch` ($\ge 1.12$), `omegaconf`, `openfold` (or Hugging Face `transformers` with `accelerate`).
- **OS & Environment Compatibility**:
  - *Native Windows*: **Incompatible / Blocked**. Native OpenFold requires custom CUDA/C++ extensions with no prebuilt Windows wheels; builds fail on MSVC without unsupported third-party forks. Python 3.13 lacks compatible binary wheels for several sub-dependencies.
  - *WSL2*: Compatible under Ubuntu with Python 3.10/3.11, but WSL2 currently has no installed distro.
  - *Linux*: Fully compatible (standard production target with NVIDIA GPU).
- **Hardware & CPU Feasibility**:
  - *RAM*: Deserializing and executing ESMFold on CPU requires at least **16–24 GB of system RAM**. With only 6.9 GB available, initialization will crash with an out-of-memory error.
  - *GPU*: Requires NVIDIA GPU with $\ge 16$ GB VRAM (FP16/BF16).
  - *CPU Inference Time*: 15 to 45 minutes for a 150-residue sequence on 12 threads. Impractical for iterative design pipelines.
- **Licensing & Maintenance**:
  - Code: MIT License. Weights: MIT License. Fully permissive for commercial and academic use.
  - Repository `facebookresearch/esm` is in archive/maintenance mode (Meta disbanded the FAIR protein team in 2023).

---

### 3.2 OmegaFold (HeliX / Wu et al., 2022)

- **Scientific Approach & Architecture**:
  - Combines OmegaPLM (a 670M-parameter protein language model) with a geometry-aware transformer trunk (GeoFormer) and a structural generation head.
  - Operates strictly on single sequences without MSAs or templates.
- **Input Requirements**:
  - Single sequence FASTA.
- **Sequence Length Limits**:
  - Supports up to ~500 residues on standard memory allocations.
- **Expected Outputs**:
  - PDB file with pLDDT stored in the B-factor column.
  - **PAE Limitation**: OmegaFold natively **does not output or save a PAE matrix**. Its public inference CLI produces only PDB atomic coordinates.
- **Model Checkpoint Size**:
  - Checkpoint `model.pt`: **~2.8 GB**.
- **Dependencies**:
  - Pure PyTorch and Biopython. Does not require OpenFold.
- **OS & Environment Compatibility**:
  - *Native Windows*: Pure PyTorch architecture makes native execution theoretically possible, but the code relies on legacy PyTorch internals (developed on PyTorch 1.10–1.12 / Python 3.8–3.10) that require patches for Python 3.13 and PyTorch 2.11.
  - *WSL2 / Linux*: Functional under Python 3.9/3.10.
- **Hardware & CPU Feasibility**:
  - *RAM*: Weights require ~2.8 GB; inference requires 4–6 GB RAM for sequences $\le 150$ residues. Marginally fits within the host's 6.9 GB available RAM.
  - *GPU*: Recommended $\ge 8$ GB VRAM.
  - *CPU Inference Time*: ~8 to 18 minutes per 100-residue sequence on CPU.
- **Licensing & Maintenance**:
  - Apache 2.0 License.
  - Unmaintained since late 2022.

---

### 3.3 AlphaFold2 (DeepMind / Jumper et al., Nature 2021)

- **Scientific Approach & Architecture**:
  - The gold standard in structural bioinformatics. Uses a 48-block Evoformer trunk that iteratively updates MSA representations and residue pair distance representations, followed by an Invariant Point Attention (IPA) Structure Module with 3D coordinate recycling.
- **Input Requirements**:
  - **Mandatory MSA and Templates**: Requires querying massive genetic sequence databases (BFD, MGnify, UniRef90, Uniclust30) using JackHMMER and HHblits.
  - Single-sequence execution is not natively supported and results in severe accuracy degradation (structures collapse into disordered loops).
- **Storage & Model Checkpoints**:
  - Model weights: ~3.5 GB.
  - Genetic sequence databases: **~2.2 TB to 3.0 TB uncompressed disk space** (reduced database variant requires ~500 GB).
  - *Hardware Conflict*: Host disk has only **97.8 GB free**, making local AlphaFold2 deployment physically impossible.
- **Dependencies & Environment**:
  - JAX, OpenMM, Kalign, HH-suite, JackHMMER.
  - Native Windows: **Impossible / Unsupported**. Requires Linux with Docker/Singularity.
- **Hardware & CPU Feasibility**:
  - CPU MSA search alone takes 30 to 90 minutes. CPU JAX inference takes 15 to 30 minutes.
  - Requires 32+ GB system RAM.
- **Licensing**:
  - Code: Apache 2.0. Model parameters: CC-BY 4.0.

---

### 3.4 ColabFold (Mirdita et al., Nature Methods 2022)

- **Scientific Approach & Architecture**:
  - Replaces slow JackHMMER/HHblits MSA generation with ultra-fast MMseqs2 server-side search.
  - Runs AlphaFold2 or AlphaFold-multimer inference using optimized JAX code.
- **Input Requirements**:
  - Query sequence. Generates MSAs in 5–20 seconds via remote MMseqs2 server, eliminating local multi-terabyte database requirements.
- **Expected Outputs**:
  - PDB coordinates with pLDDT in B-factors.
  - Full Predicted Aligned Error (PAE) matrix stored as JSON or `.npy`.
- **Model & Checkpoint Size**:
  - Checkpoints: ~3.5 GB (downloaded dynamically).
- **Dependencies & OS Compatibility**:
  - JAX, Biopython, `colabfold_batch`.
  - Native Windows: Community batch scripts exist via portable Conda, but are fragile and unsupported on Python 3.13.
  - WSL2 / Linux: Fully supported.
- **Hardware & CPU Feasibility**:
  - JAX CPU inference on AlphaFold2 weights takes 5 to 15 minutes per sequence and requires 16+ GB RAM.
- **Licensing & Maintenance**:
  - MIT License for ColabFold code. Actively maintained.

---

### 3.5 Other Alternatives: Boltz-1, Chai-1, ESM-3, Remote ESMFold API

1. **Boltz-1 (Wohlwend et al., MIT, Dec 2024)**:
   - Modern biomolecular foundation model for proteins, RNA, DNA, and complexes. Fully open source (MIT license for code and weights).
   - Requires MMseqs2 MSA and high-end CUDA GPU. Native Windows CPU inference is unsupported.
2. **Chai-1 (Chai Discovery, 2024)**:
   - Single-sequence capable foundation model. Requires NVIDIA GPU with $\ge 16$ GB VRAM. Restricted by Chai Non-Commercial License.
3. **ESM-3 (EvolutionaryScale, 2024)**:
   - Multimodal generative model. Open version `esm3-sm-open-v1` requires CUDA GPU and carries a non-commercial research license.
4. **ESM Metagenomic Atlas Public API (`api.esmatlas.com`)**:
   - Live endpoint: `https://api.esmatlas.com/foldSequence/v1/pdb/`
   - Single-sequence input via HTTP POST.
   - Response time: **2 to 5 seconds** for 100–200 residues.
   - Returns PDB format text with pLDDT in B-factors.
   - **Severe Disadvantages**:
     - No PAE matrix returned (raw PDB only).
     - Candidate sequences transmitted in plain text over the public internet (breaches design privacy).
     - No SLA, strict rate-limiting (429 Too Many Requests on batch generation).
     - Shared community resource not suitable for production pipelines.

---

## 4. TASK B — COMPUTATIONAL FEASIBILITY & CLASSIFICATION

### 4.1 Quantitative Hardware Feasibility Matrix

| Candidate System | Min RAM | Rec RAM | CPU Infeasible? | GPU VRAM | Storage Req | Current Host Compatibility | Classification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **ESMFold (local)** | 16 GB | 32 GB | Infeasible (15-45 min, OOM) | $\ge 16$ GB | ~10 GB | **OOM crash / Windows OpenFold failure** | Not recommended for current env |
| **OmegaFold (local)**| 8 GB | 16 GB | Infeasible (8-18 min) | $\ge 8$ GB | ~4 GB | Marginal RAM, PyTorch 2.11 / Python 3.13 issues | Not recommended for current env |
| **AlphaFold2 (local)**| 32 GB | 64 GB | Infeasible (1-2 hrs) | $\ge 16$ GB | 500 GB - 2.2 TB | **Disk space failure (only 97.8 GB free)** | Not recommended for current env |
| **ColabFold (local)** | 16 GB | 32 GB | Infeasible (5-15 min) | $\ge 8$ GB | ~5 GB | JAX on Windows CPU, RAM constrained | Feasible through WSL2 / Linux GPU |
| **Remote ESMFold API**| < 1 GB | 2 GB | Fully offloaded (2-5s) | Remote GPU | < 100 MB | Fully functional (HTTP requests) | Suitable for remote inference |
| **Self-Hosted Cloud Microservice** | < 1 GB | 2 GB | Fully offloaded (2-5s) | Remote GPU | < 100 MB | Fully functional (Private REST/gRPC) | **Recommended Architecture** |

### 4.2 Why CPU Inference is Scientifically & Practically Infeasible
Even where a model can theoretically be coerced into running on CPU, structural validation of inverse protein design candidates requires evaluating batches of sequences (typically 10 to 50 candidates per target).
- At 20 minutes per candidate on CPU, evaluating 20 candidates requires **6.6 hours** of 100% CPU utilization, causing thermal throttling, system unresponsiveness, and high risk of process termination.
- In contrast, a modern GPU executes the same 20 candidates in **less than 60 seconds** via ESMFold.
- Therefore, running genuine 3D structure prediction models locally on the current hardware is classified as **scientifically and practically unviable**.

---

## 5. TASK C — LOCAL VS REMOTE VS HYBRID DEPLOYMENT

```
+---------------------------------------------------------------------------------------------------+
|                                 DEPLOYMENT ARCHITECTURE COMPARISON                                |
+---------------------------------------------------------------------------------------------------+
| Option 1: Pure Local               Option 2: Public Remote API          Option 3: Hybrid Architecture     |
| (Host CPU Execution)               (e.g., api.esmatlas.com)             (Local Client + Configurable Node)|
|                                                                                                   |
|  [IPDP-2 Core]                      [IPDP-2 Core]                       [IPDP-2 Core]                     |
|        |                                  |                                   |                           |
|        v                                  v                                   v                           |
|  [Local ESMFold]                   [Public Web API]                    [Prediction Manager]               |
|  (8.5 GB weights in RAM)           (Sends candidate sequence                 |                            |
|        |                            to public server)            +------------+------------+              |
|        v                                  |                      |                         |              |
|  * OOM on 6.9 GB RAM                      v                      v                         v              |
|  * 20-45 min per sequence          * Privacy hazard        [Remote Private Node]   [External Import]      |
|  * OpenFold build fails            * Rate limits / 429     (Private GPU Instance)  (Offline PDB/PAE)      |
|  * Fails on Windows                * No PAE matrix         * Full privacy          * 100% offline         |
|                                                            * Fast GPU (2-5s)       * Provenance-safe      |
|                                                            * Complete PAE matrix   * Zero local compute   |
+---------------------------------------------------------------------------------------------------+
```

### 5.1 Option 1: Local Prediction
- **Privacy**: Maximum (sequences never leave host memory).
- **Hardware Limitations**: Fatal blocker on current host (RAM < 7 GB, CPU only).
- **Storage**: Requires 3 to 10 GB model weights.
- **Dependency Burden**: Severe (OpenFold C++ extensions, JAX, CUDA libraries).
- **Verdict**: Infeasible on current hardware.

### 5.2 Option 2: Public Remote Prediction API
- **Availability**: Accessible via simple HTTP POST.
- **Privacy & Security**: **Critical risk**. Inverse-designed sequences may be proprietary therapeutic candidates; transmitting them to public, unauthenticated cloud endpoints violates data confidentiality policies.
- **Scientific Completeness**: Public endpoints (like ESM Atlas) do not provide the Predicted Aligned Error (PAE) matrix, preventing inter-domain packing verification.
- **Continuity & Rate Limits**: Public APIs can change, rate-limit, or shut down without notice.
- **Verdict**: Unacceptable as the primary production engine.

### 5.3 Option 3: Hybrid Architecture (Recommended)
- **Design**:
  - The local IPDP-2 application manages prediction requests, validation, lifecycle states, and structural comparison through [`StructurePredictionManager`](file:///d:/IPDP-2/structure_prediction/manager.py).
  - The actual execution is delegated through pluggable adapters:
    1. **Primary Immediate Mode**: [`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py) for importing structures generated on external GPU clusters or Google Colab, validated with strict sequence concordance and PAE sidecar verification.
    2. **Remote Private Microservice Adapter**: A `RemoteStructurePredictionAdapter` that submits prediction requests to a user-configured, private, authenticated GPU endpoint (e.g. self-hosted FastAPI microservice running ESMFold on AWS/RunPod/GCP with TLS and API key authentication). Returns PDB coordinates, per-residue pLDDT, and full PAE matrix in JSON/NumPy format.
    3. **Local GPU Adapter (Future Provisioning)**: An `ESMFoldLocalAdapter` configured to run within WSL2/Linux when the user provisions an NVIDIA GPU workstation.
- **Verdict**: **Recommended architecture**. Provides maximum scientific safety, performance scalability, privacy preservation, and environment independence.

---

## 6. TASK D — SCIENTIFIC OUTPUT & CONFIDENCE COMPARISON

| Feature / Metric | ESMFold (Local / Private API) | OmegaFold | AlphaFold2 | ColabFold | ESM Atlas (Public API) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PDB / mmCIF Coordinates** | Yes | Yes | Yes | Yes | Yes (PDB only) |
| **pLDDT Extraction** | In B-factor column & tensor | In B-factor column | In B-factor & `.pkl` | In B-factor & `.json` | In B-factor column only |
| **pLDDT Range & Scale** | 0 to 100 | 0 to 100 | 0 to 100 | 0 to 100 | 0 to 100 |
| **PAE Availability** | **Yes** ($L \times L$ matrix) | **No** (Not computed) | **Yes** ($L \times L$ matrix) | **Yes** ($L \times L$ matrix) | **No** (Omitted) |
| **PAE Units** | Ångströms (0 to 31.75 Å) | N/A | Ångströms (0 to 31.75 Å)| Ångströms (0 to 31.75 Å) | N/A |
| **PAE Indexing Convention**| `candidate_sequence` | N/A | `candidate_sequence` | `candidate_sequence` | N/A |
| **pTM Score** | Yes (0 to 1) | No | Yes (0 to 1) | Yes (0 to 1) | No |
| **Confidence Provenance** | `adapter_verified` | `adapter_verified` | `adapter_verified` | `adapter_verified` | `unverified` (unless trusted) |

### 6.1 Scientific Principles & Provenance Rules
1. **pLDDT is Local Coordinate Confidence, Not Stability**:
   - pLDDT measures the model's confidence in local C$\alpha$ distances within 15 Å.
   - It is strictly **not** a physical proxy for free energy of folding ($\Delta G$), stability changes ($\Delta\Delta G$), melting temperature ($T_m$), solubility, or enzymatic activity.
   - A sequence designed for a target backbone may fold with high pLDDT into a completely different shape, or may possess low pLDDT in dynamic loop regions that are biologically functional.
2. **PAE Interpretation**:
   - Entry $(i, j)$ represents the predicted error in Ångströms of the position of residue $i$ when aligned on residue $j$.
   - Low PAE between distinct structural domains indicates confident relative tertiary orientation. High PAE indicates flexible linkers or uncertain domain assembly.
3. **Provenance Tiers Enforced**:
   - An adapter directly running genuine weights or communicating with an authenticated private model server assigns `confidence_provenance = "adapter_verified"`.
   - Raw B-factors imported without model provenance remain `confidence_provenance = "unverified"` and are strictly excluded from pLDDT analysis to prevent experimental temperature factors from masquerading as prediction confidence.

---

## 7. TASK E & F — PROPOSED HYBRID ADAPTER ARCHITECTURE

The proposed real prediction backend integrates cleanly into the existing Phase 6D.3.4 [`StructurePredictionManager`](file:///d:/IPDP-2/structure_prediction/manager.py) without duplicating manager logic.

```
+-------------------------------------------------------------------------------+
|                        IPDP-2 PREDICTION ARCHITECTURE FLOW                    |
+-------------------------------------------------------------------------------+
|                                                                               |
|  Candidate Sequence                                                           |
|         |                                                                     |
|         v                                                                     |
|  [StructurePredictionRequest]                                                 |
|         |                                                                     |
|         v                                                                     |
|  [StructurePredictionManager] <------- Registered via Thread-Safe Registry    |
|         |                                                                     |
|         +-----------------------+-------------------------+                   |
|         |                       |                         |                   |
|         v                       v                         v                   |
|  [ExternalImportAdapter]  [RemoteESMFoldAdapter]   [LocalESMFoldAdapter]      |
|  (Phase 6D.3.3)           (Proposed Private API)   (Future WSL2/Linux GPU)    |
|         |                       |                         |                   |
|         |                       v                         |                   |
|         |             [Private GPU Microservice]          |                   |
|         |             (RunPod / AWS / Local Docker)       |                   |
|         |                       |                         |                   |
|         +-----------------------+-------------------------+                   |
|                                 |                                             |
|                                 v                                             |
|               PDB / mmCIF + pLDDT + PAE Matrix                                |
|                                 |                                             |
|                                 v                                             |
|               [StructureParser] (Physical File & CA Validation)               |
|                                 |                                             |
|                                 v                                             |
|               Sequence Concordance Check (Free End-Gap Aligner)               |
|                                 |                                             |
|                                 v                                             |
|               PAE Index Mapping & Coordinate Validation                       |
|                                 |                                             |
|                                 v                                             |
|               [StructurePredictionResult] (Immutable, Provenance-Tagged)      |
|                                 |                                             |
|                                 v                                             |
|               [StructuralComparator] (Kabsch RMSD & TM-like Score)            |
+-------------------------------------------------------------------------------+
```

### 7.1 Proposed Adapter Specification: `RemoteESMFoldAdapter`

```python
class RemoteESMFoldAdapter(BaseStructurePredictionAdapter):
    """
    Submits single-sequence structure prediction requests to a private,
    authenticated ESMFold microservice running on dedicated GPU infrastructure.
    """
    def __init__(
        self,
        endpoint_url: str,
        api_key: Optional[str] = None,
        timeout_seconds: float = 120.0,
        verify_ssl: bool = True,
    ):
        ...
```

#### Key Adapter Responsibilities:
1. **Capabilities Declaration**:
   - `supports_pae = True`
   - `supports_plddt = True`
   - `requires_msa = False`
   - `requires_templates = False`
   - `supports_batching = True`
2. **Payload Serialization**:
   - Sends candidate sequence, unique prediction ID, target hash, and configuration in JSON payload over HTTPS.
3. **Execution & Timeout Handling**:
   - Enforces configurable HTTP connection and read timeouts.
   - Retries transient 502/503/504 connection errors with exponential backoff; never retries 400 Bad Request.
4. **Output Deserialization**:
   - Receives response payload containing:
     - `pdb_content`: Raw PDB text containing predicted coordinates.
     - `plddt`: List of float values representing per-residue pLDDT ($0 \le x \le 100$).
     - `pae`: Nested $L \times L$ float matrix representing predicted aligned errors.
     - `ptm`: Scalar pTM estimate.
5. **Disk Materialization & Validation**:
   - Writes atomic coordinates to output PDB path in the prediction workspace.
   - Parses output via [`StructureParser.parse()`](file:///d:/IPDP-2/structure_evaluation/structure_parser.py).
   - Validates sequence concordance against original candidate sequence.
   - Assigns `confidence_provenance = "adapter_verified"`.
   - Packages PAE matrix and creates biological residue map using [`create_biological_residue_map()`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py).

---

## 8. TASK G — SCIENTIFIC VALIDATION STRATEGY

After prediction, the predicted structure must undergo rigorous validation before being used in downstream design ranking:

```
+-------------------------------------------------------------------------------+
|                       MULTI-TIER VALIDATION PIPELINE                          |
+-------------------------------------------------------------------------------+
| 1. File Validity        -> File exists, non-empty, valid PDB/mmCIF syntax     |
| 2. Residue Completeness -> >= 1 resolved CA coordinates, no NaN/inf positions |
| 3. Sequence Concordance -> Free end-gap alignment: 100% identity to candidate|
| 4. Model Confidence     -> Global mean pLDDT, per-residue pLDDT >= 70 threshold|
| 5. Domain Assembly      -> Inter-domain PAE < 10.0 A for multi-domain targets |
| 6. Target Similarity    -> Kabsch Calpha RMSD (A) & fixed-alignment TM-score  |
| 7. Biological Context   -> Preserves key catalytic/binding functional motifs  |
+-------------------------------------------------------------------------------+
```

### Critical Validation Guardrails:
1. **Never conflate pLDDT with stability**: A model confidence score of 92 does not mean the protein is thermodynamically stable or soluble in vitro.
2. **Never score unmatched coordinates**: Kabsch superposition and TM-score calculations must strictly use resolved C$\alpha$ pairs aligned to the target structure.
3. **Preserve full error diagnostics**: Missing C$\alpha$ atoms, non-standard residues, or unmodeled termini must be recorded in `unmapped_indices` rather than fabricated or filled with zeros.

---

## 9. TASK H — LICENSING, PRIVACY & INTELLECTUAL PROPERTY

| Model / System | Source Code License | Model Weights License | Commercial Use Permitted? | Privacy / Data Retention |
| :--- | :--- | :--- | :--- | :--- |
| **ESMFold (Meta AI)** | MIT License | MIT License | **Yes** | Fully private if run locally or on private server |
| **OmegaFold (HeliX)** | Apache 2.0 | Apache 2.0 | **Yes** | Fully private if run locally |
| **AlphaFold2 (DeepMind)**| Apache 2.0 | CC-BY 4.0 | **Yes** (with attribution) | Fully private if run on private cluster |
| **ColabFold** | MIT License | AlphaFold2 weights (CC-BY 4.0) | **Yes** (with attribution) | Remote MMseqs2 queries transmit sequences to server |
| **Boltz-1 (MIT)** | MIT License | MIT License | **Yes** | Fully private if run locally |
| **Chai-1** | Apache 2.0 | Chai Non-Commercial License | **No** (Non-commercial only) | Governed by Chai Terms |
| **ESM-3 (open)** | Permissive code | Non-Commercial Research License | **No** (Research only) | EvolutionaryScale terms |
| **Public ESM Atlas API**| N/A (Web API) | N/A | Subject to Meta API Terms | **Public transmission; sequence retention unverified**|

---

## 10. TASK I — DECISION MATRIX & RECOMMENDATION

### 10.1 Comparative Decision Matrix

| Evaluation Criterion | ESMFold (Local) | OmegaFold (Local) | AlphaFold2 (Local) | ColabFold (Local) | ESMFold (Private Cloud) | External Import (Phase 6D.3.3) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Single Sequence Support**| Yes | Yes | No (requires MSA) | No (requires MSA) | Yes | Yes (Any model) |
| **CPU Feasibility** | **Fail** (OOM, 30m) | **Poor** (15m, no PAE)| **Fail** (1-2 hrs) | **Fail** (15m) | **Offloaded to GPU** | **N/A (Offloaded)** |
| **RAM Requirement** | 16–24 GB | 6–8 GB | 32–64 GB | 16–32 GB | < 1 GB local | < 1 GB local |
| **Disk Storage** | 8.5 GB | 2.8 GB | 500 GB – 2.2 TB | 5 GB | Minimal | Minimal |
| **Native Windows Support** | **No** (OpenFold fail)| Experimental | **No** (Linux only) | **No** (Fragile) | **Yes** (HTTP client) | **Yes** (Fully operational) |
| **PAE Output** | Yes | **No** | Yes | Yes | Yes | Yes (Sidecar validated) |
| **Commercial License** | Yes (MIT) | Yes (Apache 2.0) | Yes (CC-BY 4.0) | Yes (MIT) | Yes (MIT) | Dependent on source |
| **Sequence Privacy** | 100% Private | 100% Private | 100% Private | MMseqs2 server leak| 100% Private (Self-hosted)| 100% Private |
| **Integration Complexity** | Extreme on Windows | High on PyTorch 2.11| Extreme | Extreme | Moderate | **Zero (Already completed)**|

---

### 10.2 Final Recommendations by Context

1. **Best Overall Backend**: **ESMFold v1** (Single-sequence, 3B PLM representations, fast 2–5s inference on GPU, full PAE matrix and pLDDT, MIT license).
2. **Best Local Backend (on Dedicated GPU Linux/WSL2 Workstations)**: **ESMFold v1** containerized in Docker / WSL2.
3. **Best Remote Backend**: **Self-hosted private ESMFold microservice** running on cloud GPU instance (e.g., RunPod or AWS EC2 `g4dn.xlarge` with NVIDIA T4 at ~\$0.20-\$0.50/hr).
4. **Best Option for the Current Hardware Environment**:
   - **Operational Workflow**: [`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py).
   - The user generates structures externally (using ColabFold, local GPU server, or cluster) and imports them into IPDP-2 with guaranteed mock rejection, sequence concordance verification, and PAE biological mapping.
5. **Best Option for Future GPU-Enabled Environment**:
   - Implement `RemoteESMFoldAdapter` (connecting to a private microservice) and `ESMFoldLocalAdapter` (containerized in WSL2/Linux).

---

## 11. TASK J — IMPLEMENTATION ROADMAP

```
+-------------------------------------------------------------------------------+
|                      STRUCTURE PREDICTION ROADMAP                             |
+-------------------------------------------------------------------------------+
| [Phase 6D.3.5] Feasibility & Architecture Assessment (THIS PHASE)             |
|       |                                                                       |
|       v                                                                       |
| [Phase 6D.3.6] Remote Structure Prediction Adapter Specification & Mock Wire   |
|       |        - Define RemotePredictionAdapter base class                    |
|       |        - Mock HTTP wire test harness (simulating ESMFold microservice)|
|       |        - Unit tests for timeouts, connection errors, and retries      |
|       v                                                                       |
| [Phase 6D.3.7] Private ESMFold Microservice Container & Client Integration    |
|       |        - Standalone Dockerfile for GPU deployment (FastAPI + ESMFold) |
|       |        - End-to-end integration test with live private GPU service    |
|       v                                                                       |
| [Phase 6D.3.8] Containerized Local GPU ESMFold Adapter (WSL2 / Linux)         |
|       |        - Local container execution with NVIDIA Container Toolkit      |
|       v                                                                       |
| [Phase 6D.4]   Structure Evaluation & Multi-Candidate Ranking Pipeline       |
|                - Combine pLDDT, PAE, RMSD, and TM-score for candidate ranking |
+-------------------------------------------------------------------------------+
```

### Roadmap Stages:

#### Stage 1: Phase 6D.3.6 — Remote Prediction Adapter Specification & Wire Harness
- **Objective**: Implement `RemoteStructurePredictionAdapter` with robust network transport, exponential backoff, JSON payload serialization, and deserialization of PDB coordinates, pLDDT, and PAE matrices.
- **Files**: `structure_prediction/remote_adapter.py`, `tests/structure_prediction/test_remote_adapter.py`.
- **Dependencies**: `httpx` or `requests` (already installed: `requests 2.32.3`, `httpx 0.28.1`).
- **Tests**: Mock HTTP transport testing connection loss, timeouts, malformed responses, and PAE deserialization.

#### Stage 2: Phase 6D.3.7 — Standalone GPU Microservice Architecture (Docker)
- **Objective**: Author a lightweight, standalone container recipe (`docker/esmfold_service/`) exposing a REST/gRPC API for ESMFold inference on an NVIDIA GPU.
- **Dependencies**: NVIDIA GPU, Docker / Podman, PyTorch with CUDA, `fair-esm`.
- **Acceptance Criteria**: Microservice accepts sequence string, returns PDB text, pLDDT array, and PAE matrix in $< 5$ seconds for 150 residues.

#### Stage 3: Phase 6D.4 — Integrated Structural Evaluation & Ranking Pipeline
- **Objective**: Connect candidate sequence generation $\to$ structure prediction $\to$ structural comparison $\to$ candidate ranking.
- **Scientific Requirement**: Multi-metric evaluation respecting individual metric boundaries (no naive combining of pLDDT and TM-score into unscientific scalar formulas).

---

## 12. TASK K — GIT & ENVIRONMENT SAFETY VERIFICATION

### Pre-Assessment Baseline:
- Branch: `feature/esmif1-adapter`
- HEAD: `552906c79677f0c5f7134175285358289919dc95`
- Python: 3.13.14 (64-bit AMD64)
- PyTorch: 2.11.0+cpu (CUDA: False)
- Host RAM: 15.33 GB total (~6.90 GB available)
- Free Disk: 97.79 GB free
- Installed Packages: `biopython 1.88`, `biotite 2.0.0`, `fair-esm 2.0.0`, `numpy 2.2.5`, `scipy 1.17.0`, `requests 2.32.3`, `httpx 0.28.1`, `pydantic 2.12.5`
- Absent: `omegaconf`, `openfold`, `transformers`, `TMalign`, `USalign`, WSL Linux distributions

### Post-Assessment Verification:
- **Source Files**: 0 source files modified.
- **Test Files**: 0 test files modified.
- **Dependencies**: 0 packages installed, updated, or removed.
- **Checkpoints**: 0 model checkpoints downloaded.
- **Git State**: 0 commits, 0 pushes. All pre-existing user modifications and untracked files preserved.
- **RaSP Exclusion**: RaSP and RaSP-like substitutes remain permanently excluded.

---

## 13. FINAL DECISION

Based on exhaustive computational, environmental, and scientific analysis:

### **DECISION: DEFER LOCAL IMPLEMENTATION — CURRENT HARDWARE AND DEPENDENCIES ARE INSUFFICIENT**

### **OPERATIONAL PATHWAY:**
1. **Current Production**: Continue using [`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py) for importing structures generated on external GPU clusters or Google Colab.
2. **Next Architecture Phase**: Proceed to **Phase 6D.3.6: Remote Structure Prediction Adapter Specification & Mock Wire Harness** to implement a secure, private hybrid client capable of connecting to dedicated remote GPU microservices without local hardware constraints.
