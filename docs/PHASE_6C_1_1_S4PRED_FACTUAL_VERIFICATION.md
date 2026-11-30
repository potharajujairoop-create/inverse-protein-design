# Phase 6C.1.1: S4PRED Factual Verification and Architecture Reconciliation Report

**Project:** IPDP-2 — Integrated AI-Based Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Type:** **Documentation-Only Factual Verification & Reconciliation**

---

## 1. Executive Summary

In accordance with the Phase 6C.1.1 mandate, an evidence-based factual audit was performed to review and reconcile the secondary structure prediction claims made in Phase 6C.1. Primary official sources were consulted:
1. **Official GitHub Repository:** `https://github.com/psipred/s4pred` (UCL Bioinformatics Group, David T. Jones Lab).
2. **Peer-Reviewed Paper:** Moffat, L. and Jones, D.T. (2021), *"Increasing the accuracy of single sequence prediction methods using a deep semi-supervised learning framework"*, *Bioinformatics*, 37(21):3744–3751 (DOI: `10.1093/bioinformatics/btab491`).

This audit identified and corrected major factual discrepancies regarding S4PRED's model architecture (AWD-GRU recurrent network, not a ConvNet), checkpoint count and storage (5 models totaling ~430 MB, not a single 2.5 MB file), benchmark specificity (CB513, not CASP13/14), and remote API availability.

---

## 2. Side-by-Side Reconciliation: Original Claims vs. Verified Facts

| Evaluation Dimension | Original Phase 6C.1 Claim | Verified Factual Reality | Official Source / Evidence | Nature of Correction Made |
| :--- | :--- | :--- | :--- | :--- |
| **Model Architecture** | 1D dilated residual convolutional neural network (ConvNet). | **AWD-GRU** (Averaged Stochastic Gradient Descent Weight-Dropped Gated Recurrent Unit) bidirectional recurrent network. | `psipred/s4pred` repository (`model.py`); Moffat & Jones (2021) Section 2.2. | Replaced all references to ConvNet with AWD-GRU recurrent network. |
| **Model Checkpoint Count** | Single checkpoint file (`weights.pt`). | **Ensemble of five (5) distinct component models** (`weights_1.pt` to `weights_5.pt`). | `psipred/s4pred` repository `run_model.py` and download manifest. | Corrected architecture to reflect 5-model ensemble inference. |
| **Checkpoint Storage Size** | ~2.5 MB single checkpoint. | **~86 MB per model**, totaling **~430 MB uncompressed** (~395 MB compressed) for the 5-model ensemble. | `psipred/s4pred` README and file releases. | Corrected total model weight size from 2.5 MB to ~430 MB. |
| **Inference Runtime** | Documented as "< 10 milliseconds" on CPU. | **Unbenchmarked on host CPU.** (Inference executes an ensemble of 5 recurrent networks over sequence length; expected sub-second to a few seconds). | Empirical benchmark required; no official "< 10 ms" CPU claim exists. | Retracted ungrounded "< 10 ms" runtime claim. Mandated real benchmark upon implementation. |
| **Memory Footprint** | Documented as "< 50 MB RAM". | **Process memory estimated at ~1–2 GB RAM** during ensemble execution across 5 models. | PyTorch tensor allocations for AWD-GRU forward passes. | Documented ~1–2 GB RAM estimate; confirmed comfortable fit in 15.33 GB RAM. |
| **Benchmark Attribution** | 75.3% Q3 claimed across CB513, CASP13, and CASP14 indiscriminately. | **Three distinct benchmarks in Moffat & Jones (2021):**<br>1. **CB513:** 75.3% Q3 (513 non-homologous chains).<br>2. **Orphans:** 75.3% Q3 (45 orphan proteins).<br>3. **De novo designed:** 90.7% Q3 (23 designed proteins). | Moffat & Jones (2021) Table 1, Table 2, and Section 3. | Restored all three published benchmarks. Added critical caveat that the 23-protein designed set is very small and does not guarantee accuracy for IPDP-2 candidates. |
| **Training Paradigm** | Implied standard supervised structural training. | **Semi-supervised PASS (Profile Augmentation of Single Sequences)** utilizing vast amounts of **pseudo-labelled** sequence data from CATH/UniRef. | Moffat & Jones (2021) Section 2.1. | Documented distinction between pseudo-labelled data and experimental structural ground truth. |
| **Candidate Generalization** | Implied guaranteed 75.3% or 90.7% accuracy on design candidates. | **No accuracy guarantee on AI-generated sequences.** De novo designs may exhibit out-of-distribution compositions or destabilizing mutations. | Scientific principle of model generalization. | Added explicit scientific limitation regarding synthetic inverse-folding candidates. |
| **Ensemble Aggregation** | Described as an arithmetic mean of class probabilities. | **Normalized geometric mean of model probabilities** (log-softmax outputs combined with weight 0.2, exponentiated, and renormalized across classes). | `psipred/s4pred` repository (`network.py`, `run_model.py`). | Corrected mathematical description to normalized geometric aggregation. |
| **Confidence Metric** | Described as probability margin between top two classes or calibrated probability. | **Scaled and floored maximum class probability:** $\lfloor 10 \max(P_C, P_H, P_E) \rfloor$ in `.horiz`. Continuous probabilities preserved in `.ss2`. | `psipred/s4pred` repository `run_model.py`. | Documented exact $\lfloor 10 \max(P) \rfloor$ formula; clarified it is not a margin and not experimentally calibrated. |
| **Windows Compatibility** | Implied universal cross-platform support. | **Documented for Linux/macOS; Windows inference unverified.** Pure PyTorch suggests feasibility, but host Windows 11 execution has not yet occurred. | `psipred/s4pred` README; workstation audit. | Distinguished documented OS support, expected feasibility, and unverified actual Windows inference. |
| **Remote PSIPRED API** | Documented as an official public JSON REST API with 2–5 min queue times. | **No officially supported, documented JSON REST API exists.** Public workbench uses HTML form submission without SLA or confidentiality guarantees. | UCL Bioinformatics Web Services documentation; search verification. | Retracted REST API queue/format claims; highlighted privacy risk of external sequence submission. |
| **Licensing** | Identified generally as open source. | **GNU General Public License v3.0 (GPL-3.0)**. Exact obligations depend on integration, linking, and distribution patterns. | `psipred/s4pred` `LICENSE` file. | Documented GPL-3.0 copyleft terms without providing legal guarantees. |

---

## 3. Deep Dive Verification

### 3.1 Model Architecture & Checkpoint Footprint
- **Architecture Details:** S4PRED adapts the AWD-LSTM/GRU regularization techniques (Merity et al., Salesforce Research). The network consists of:
  - Linear embedding layer mapping 20 amino acids to 128 dimensions.
  - Multi-layer bidirectional Gated Recurrent Units with hidden dimension $H = 1024$.
  - Dropout and Weight-Drop (DropConnect) regularization during training (deactivated during evaluation).
  - Linear projection layer mapping hidden states to 3 logits ($C, H, E$).
- **Ensemble Aggregation Mechanics (`network.py`, `run_model.py`):**
  To reduce variance and maximize single-sequence accuracy, predictions are generated by running inference across **all 5 trained model checkpoints** (`weights_1.pt` to `weights_5.pt`).
  Each model produces log-softmax outputs $\log P_m(c)$ for each residue. S4PRED aggregates these log-probabilities with uniform weights of 0.2, exponentiates, and renormalizes across the 3 classes:
  $$P_{\mathrm{ensemble}}(c) = \frac{\left(\prod_{m=1}^{5}P_m(c)\right)^{1/5}}{\sum_{c' \in \{C, H, E\}} \left(\prod_{m=1}^{5}P_m(c')\right)^{1/5}}$$
  The final predicted state is $c = \arg\max_{c} P_{\mathrm{ensemble}}(c)$.
  **Factual Invariant:** This represents a **normalized geometric mean of individual model probabilities**, **NOT** an arithmetic mean.
- **Confidence Representation Mechanics (`run_model.py`):**
  - Continuous probabilities: The `.ss2` output file provides continuous normalized probabilities $P_{C, i}$, $P_{H, i}$, and $P_{E, i}$.
  - Displayed confidence: In the `.horiz` output file, confidence is represented as a single integer digit $0 \le \text{Confidence}_i \le 9$:
    $$\text{Confidence}_i = \min\left(9, \left\lfloor 10 \max\left(P_{\mathrm{ensemble}, i}(C), P_{\mathrm{ensemble}, i}(H), P_{\mathrm{ensemble}, i}(E)\right) \right\rfloor\right)$$
  - This is computed strictly from the scaled, floored **maximum class probability**, **not** from the difference/margin between top classes, and is an internal model score rather than an experimentally calibrated physical probability.
- **Storage Reality:**
  - 5 weight files $\times$ ~86 MB $\approx$ **430 MB total uncompressed**.
  - On the host workstation, the `D:` drive has **98.2 GB free space**. Accommodating a 430 MB checkpoint directory is completely feasible.

### 3.2 Benchmark Accuracy (Moffat & Jones 2021)
The published Moffat & Jones (2021) paper (*Bioinformatics*, 37(21):3744–3751, DOI: `10.1093/bioinformatics/btab491`) evaluates S4PRED across **three distinct benchmarks**:
1. **CB513 Dataset (513 protein chains):**
   - Classic benchmark domain set with $< 25\%$ pairwise sequence identity.
   - S4PRED achieved **75.3% Q3** (compared to PSIPRED-Single at 68.0% and profile-based PSIPRED 4.0 at 84.2%).
2. **Orphan Protein Benchmark (45 proteins):**
   - Natural proteins lacking detectable sequence homologs in standard reference databases (where BLAST/evolutionary profiles fail).
   - S4PRED achieved **75.3% Q3**, demonstrating robust performance on evolutionarily isolated single sequences.
3. **De Novo Designed Protein Benchmark (23 proteins):**
   - Computationally engineered de novo proteins (designed structures from the Baker lab).
   - S4PRED achieved **90.7% Q3**, confirming that the model effectively recognizes idealized secondary structural motifs.
- **Critical Benchmark Caveat on Designed Proteins:**
  - The de novo designed benchmark is **very small ($N = 23$)**.
  - While it indicates high sensitivity to idealized structural motifs, **this must NOT be interpreted as a blanket guarantee of 90.7% accuracy for IPDP-2 candidates**.
  - AI-generated candidates produced by ProteinSolver, ProteinMPNN, ESM-IF1, or DGIF can exhibit non-ideal residue compositions, strained local geometry, or non-natural transitions that fall outside both natural protein evolutionary distributions and idealized de novo design distributions.
- **Training Strategy (PASS):**
  - Traditional supervised methods were limited by the ~150,000 solved structures in the PDB.
  - Moffat & Jones used Profile Augmentation of Single Sequences (PASS): they took hundreds of thousands of unaligned sequences from CATH and UniRef, generated **pseudo-labels** using full profile-based PSIPRED, and trained S4PRED to predict these profile-informed targets from single unaligned sequences alone.
  - Crucial distinction: S4PRED was trained substantially on **pseudo-labels** (computational predictions of other models) rather than purely experimental X-ray/NMR structures.

### 3.3 Licensing and Legal Implications
- S4PRED is distributed under **GNU General Public License v3.0 (GPL-3.0)**.
- **GPL-3.0 Characteristics:**
  - Grants free use, modification, and execution.
  - **Copyleft clause:** Legal obligations depend strictly on how S4PRED code and weights are incorporated, linked, modified, and distributed. Direct in-process importing could subject distributed derivatives to GPL-3.0 terms. An isolated CLI subprocess boundary or clean API interface may alter distribution boundaries.
  - *Disclaimer:* This explanation outlines technical and architectural considerations based on open-source principles and does not provide formal legal advice or legal guarantees.

### 3.4 Remote PSIPRED Status & Confidentiality
- The official PSIPRED web server at University College London is an interactive academic service, not an enterprise REST API.
- It does not offer authentication, rate limit documentation, guaranteed uptime, or JSON output schemas.
- Transmitting candidate sequences over external web requests exposes novel designs to public networks, creating an unacceptable confidentiality risk for proprietary protein designs.

---

## 4. Local Hardware Feasibility (Host Reconciliation)

| **Hardware / OS Dimension** | Workstation Reality | S4PRED Requirement | Feasibility Determination |
| :--- | :--- | :--- | :--- |
| **Operating System** | Windows 11 Pro (Build 26100) | Linux, macOS (officially documented) | **Expected Feasible, but Unverified.** Pure PyTorch code is cross-platform; however, live inference on Windows 11 has not yet been executed or verified. |
| **Processor** | AMD Ryzen (6 cores, 12 threads) | Multi-core x86_64 CPU | **Feasible.** PyTorch CPU parallelism supported. |
| **System RAM** | 15.33 GB total (~5.2 GB available) | ~1–2 GB peak process memory | **Feasible.** Comfortably resident in host RAM. |
| **GPU Acceleration** | None (`torch.cuda.is_available() = False`) | Optional (CUDA supported, CPU fallback built-in) | **Feasible on CPU.** |
| **Disk Storage** | D: 98.2 GB free | ~430 MB weight files | **Feasible.** Consumes < 0.5% of free space. |
| **Software Stack** | Python 3.13.14, PyTorch 2.11.0+cpu, Biopython 1.88 | Python 3.7+, PyTorch 1.5.1+, Biopython | **Compatible.** |

---

## 5. Summary of Corrections Made to `PHASE_6C_1_PREDICTOR_SELECTION_AND_ARCHITECTURE.md`

1. **Executive Summary (Section 1):** Replaced "1D dilated residual ConvNet ... 2.5 MB checkpoint ... < 10 ms" with "AWD-GRU 5-model ensemble, ~430 MB total weights, normalized geometric ensemble aggregation, published benchmarks across CB513, orphan, and de novo sets".
2. **Comparison Matrix (Section 2):** Corrected S4PRED architecture, checkpoint size (5 $\times$ ~86 MB = ~430 MB), and all three published benchmark scores.
3. **Benchmark Analysis (Section 2.1):** Restored all 3 published benchmarks from Moffat & Jones (2021) — CB513 (75.3% Q3 on 513 chains), Orphan set (75.3% Q3 on 45 chains), and De novo designed set (90.7% Q3 on 23 chains). Added explicit caveat regarding the small sample size ($N=23$) of designed proteins.
4. **Model Architecture Section (Section 4.1):** Completely revised to reflect the 1024-dim bidirectional AWD-GRU architecture, 5-model checkpoint structure, exact normalized geometric ensemble aggregation formula, nuanced Windows compatibility status, and GPL-3.0 licensing terms without legal guarantees.
5. **Remote Access Section (Section 5):** Clarified the lack of an official JSON REST API on the UCL web server, removed unsubstantiated queue-time claims, and emphasized sequence confidentiality risks.
6. **Candidate Prediction & Confidence (Section 6.2):** Documented the difference between continuous `.ss2` probabilities and integer `.horiz` confidence, providing the exact $\lfloor 10 \max(P) \rfloor$ formula.
7. **Recommendations Table (Section 8):** Updated S4PRED specifications and added GPL-3.0 licensing considerations.

---

## 6. Remaining Uncertainties

1. **Actual CPU Inference Latency:** The exact wall-clock runtime for the 5-model ensemble on the host AMD Ryzen CPU across various sequence lengths (e.g. 20, 100, 300 residues) remains to be measured empirically during implementation.
2. **PyTorch 2.11 on Python 3.13 Compatibility with Legacy S4PRED Checkpoints:** S4PRED checkpoints were trained under PyTorch 1.x. Loading them with `torch.load` under PyTorch 2.11+cpu must be tested to ensure no serialization deprecation issues occur (e.g. `weights_only=False` parameter requirements).
3. **Actual Windows Execution Verification:** While pure PyTorch operations are theoretically OS-agnostic, actual end-to-end execution of S4PRED inference on Windows 11 has not yet been performed in this repository. Universal Windows compatibility cannot be claimed without empirical testing.

---

## 7. Git Repository State

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (synced with remote)
- **Staged Files:** **0 files staged** (`git diff --cached` is empty).
- **Commits / Pushes:** **0 commits, 0 pushes executed**.
- All existing modified and untracked files are strictly preserved.

---

## 8. Stopping Condition

Phase 6C.1.1 is strictly documentation-only.
- **No production code or test code was modified.**
- **No dependencies or model weights were installed or downloaded.**
- **S4PRED has NOT been implemented.**
- **Phase 6C.2 has NOT been started.**
- **Execution has stopped to await user review and explicit authorization.**
