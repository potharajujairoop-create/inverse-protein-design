# Phase 6C.1.2: S4PRED Ensemble, Confidence, and Benchmark Corrections

**Project:** IPDP-2 — Integrated AI-Based Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Type:** **Documentation-Only Factual and Mathematical Correction**

---

## 1. Executive Summary

In accordance with the Phase 6C.1.2 directive, a final mathematical, algorithmic, and benchmark reconciliation was performed on the secondary structure prediction documentation for IPDP-2.

This report comprehensively reconciles and documents the exact scientific mechanics of **S4PRED** (Moffat & Jones, *Bioinformatics* 2021) based on primary source analysis of the peer-reviewed publication (DOI: `10.1093/bioinformatics/btab491`) and the official UCL implementation (`network.py`, `run_model.py`):
1. **Benchmark Scope Restored:** S4PRED evaluated three distinct benchmarks: **CB513 (75.3% Q3)**, **orphan proteins (75.3% Q3 on 45 chains)**, and **de novo designed proteins (90.7% Q3 on 23 chains)**. The small sample size ($N=23$) of the designed protein set is explicitly documented, and no guaranteed 90.7% accuracy is claimed for IPDP-2 candidates.
2. **True Ensemble Aggregation:** S4PRED combines component model predictions via **normalized geometric aggregation of class probabilities** (logarithmic opinion pooling across log-softmax outputs with weight 0.2), **not** an arithmetic mean.
3. **True Confidence Calculation:** S4PRED `.horiz` output generates integer confidence characters $0 \le \text{Conf} \le 9$ computed directly from the floored scaled **maximum class probability** ($\lfloor 10 \max(P) \rfloor$), **not** from the difference or margin between top classes, and is an internal model score rather than an experimentally calibrated physical probability.
4. **Nuanced Windows Compatibility:** The official repository specifies Linux and macOS. While pure PyTorch tensor operations theoretically support Windows, actual inference on Windows 11 with Python 3.13 / PyTorch 2.11 has **not yet been verified**.
5. **Licensing Context:** GNU General Public License v3.0 (GPL-3.0) terms apply to S4PRED code and weights; downstream obligations depend on integration and distribution architecture.

---

## 2. Side-by-Side Correction Summary

| Topic | Previous Incorrect Statement | Corrected Factual Statement | Official Source / Reference |
| :--- | :--- | :--- | :--- |
| **Benchmark Attribution** | Benchmark performance was either generalized to CASP or restricted to CB513 alone without distinguishing orphan and de novo sets. | Moffat & Jones (2021) evaluated **three distinct benchmarks**: (1) **CB513** (75.3% Q3 across 513 chains); (2) **Orphans** (75.3% Q3 across 45 chains); (3) **De novo designed** (90.7% Q3 across 23 chains). | Moffat & Jones (2021), *Bioinformatics*, DOI: `10.1093/bioinformatics/btab491`, Table 1 & Table 2. |
| **Generalization to Candidates** | Implied that high benchmark scores guarantee high accuracy on AI-generated candidates. | High performance on 23 de novo designed proteins demonstrates sensitivity to idealized motifs, but **does NOT guarantee 90.7% accuracy for IPDP-2 inverse-folding candidates**, which may contain non-ideal or destabilizing motifs. | Scientific methodology; sample size limitations ($N=23$). |
| **Ensemble Aggregation** | Described as an arithmetic mean of softmax probabilities ($\frac{1}{5} \sum p_m$). | **Normalized geometric mean of class probabilities** (log-softmax outputs are combined with weights 0.2, exponentiated, and renormalized across classes). | `psipred/s4pred` repository (`network.py`, `run_model.py`). |
| **Confidence Metric** | Described as probability margin between top two classes, or as an experimentally calibrated confidence. | **Scaled and floored maximum class probability:** $\lfloor 10 \max(P_C, P_H, P_E) \rfloor$ in `.horiz`. Full continuous probabilities are stored in `.ss2`. | `psipred/s4pred` repository `run_model.py`. |
| **Windows Compatibility** | Implied full cross-platform compatibility across all operating systems. | S4PRED officially documents Linux/macOS. Pure PyTorch suggests feasibility, but **actual Windows 11 execution is unverified** in this codebase. | `psipred/s4pred` README; workstation audit. |
| **Licensing** | Described generally as open source without qualifying distribution obligations. | Distributed under **GNU General Public License v3.0 (GPL-3.0)**. Exact copyleft obligations depend on coupling and distribution patterns; no legal guarantees are provided. | `psipred/s4pred` `LICENSE`. |

---

## 3. Deep Dive: Benchmark Scope and Candidate Generalization

### 3.1 The Three Published Benchmarks

Moffat & Jones (2021) conducted extensive evaluation of single-sequence secondary structure prediction across three rigorously separated benchmarks:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                      S4PRED Published Benchmark Results (Q3 Accuracy)                  │
├──────────────────────────────┬─────────────────────────┬───────────────────────────────┤
│ Benchmark Dataset            │ Sample Size             │ Published S4PRED Q3 Accuracy │
├──────────────────────────────┼─────────────────────────┼───────────────────────────────┤
│ CB513 Dataset                │ 513 protein chains      │ 75.3%                         │
│ Orphan Protein Dataset       │ 45 protein chains       │ 75.3%                         │
│ De Novo Designed Dataset     │ 23 protein chains       │ 90.7%                         │
└──────────────────────────────┴─────────────────────────┴───────────────────────────────┘
```

1. **CB513 Dataset (Cuff & Barton 1999):**
   - Comprises 513 non-homologous protein chains with pairwise sequence identity $< 25\%$.
   - S4PRED achieved **75.3% Q3**, outperforming PSIPRED-Single (68.0%) and SPIDER3-Single (72.5%), and approaching profile-based PSIPRED 4.0 (84.2%).
2. **Orphan Protein Dataset:**
   - Comprises 45 natural proteins that have no detectable sequence homologs in standard reference databases (UniRef90).
   - Because standard profile-based methods (such as PSIPRED with PSI-BLAST or NetSurfP with HHblits) cannot build evolutionary profiles for orphan proteins, their accuracy drops significantly. S4PRED retained **75.3% Q3**, demonstrating that the semi-supervised PASS pretraining captures single-sequence biophysical patterns without relying on evolutionary alignments.
3. **De Novo Designed Protein Dataset:**
   - Comprises 23 computationally designed de novo proteins from the Baker lab and collaborators (e.g. designed $\alpha\beta$ plait, TIM barrels, coiled coils).
   - S4PRED achieved **90.7% Q3**. Designed proteins often feature idealized backbone geometry, canonical hydrogen bonding patterns, and strong local secondary structure propensities, making their secondary structure states highly recognizable to deep neural networks.

### 3.2 Critical Scientific Caveat on Designed Proteins

> [!CAUTION]
> The de novo designed protein benchmark contains only **23 proteins ($N = 23$)**.
> 
> High accuracy on 23 curated, experimentally verified, highly stable de novo designs **must NOT be interpreted as a blanket guarantee of 90.7% prediction accuracy for IPDP-2 candidates**.
> 
> In IPDP-2:
> - Inverse-folding models (ProteinSolver, ProteinMPNN, ESM-IF1) and DGIF generate candidate sequences exploring broad mutation landscapes.
> - Candidates may possess novel sequence patterns, atypical charge distributions, or unrelaxed local conformations that diverge from both natural globular proteins and idealized Baker-lab designs.
> - Therefore, secondary structure prediction for generated candidates must be treated as an **in silico computational descriptor** ($Q_3^{\text{target}}$), not an experimental proof of folded stability.

---

## 4. Deep Dive: Ensemble Probability Aggregation Mechanics

### 4.1 Step-by-Step Procedure in `network.py` and `run_model.py`

In the official S4PRED implementation, the 5 component AWD-GRU models are evaluated independently on the input sequence:

1. **Log-Softmax Forward Pass:**
   For model $m \in \{1, 2, 3, 4, 5\}$, the network computes logits $z_{m,i}(c)$ for residue $i$ and class $c \in \{C, H, E\}$, applying `log_softmax`:
   $$\log P_{m,i}(c) = \log\left(\frac{\exp(z_{m,i}(c))}{\sum_{c' \in \{C, H, E\}} \exp(z_{m,i}(c'))}\right)$$

2. **Weighted Linear Combination of Log-Probabilities:**
   The ensemble applies equal weights $w_m = 0.2$ ($1/M$ with $M = 5$):
   $$\log P_{\mathrm{comb}, i}(c) = \sum_{m=1}^{5} 0.2 \log P_{m,i}(c)$$

3. **Exponentiation:**
   Exponentiating the combined log values yields the unnormalized geometric product:
   $$\exp\left(\log P_{\mathrm{comb}, i}(c)\right) = \exp\left(\sum_{m=1}^{5} 0.2 \log P_{m,i}(c)\right) = \prod_{m=1}^{5} \left(P_{m,i}(c)\right)^{1/5}$$

4. **Renormalization Across Classes:**
   To obtain a valid probability distribution summing to 1 across $\{C, H, E\}$, the values are normalized:
   $$P_{\mathrm{ensemble}, i}(c) = \frac{\left(\prod_{m=1}^{5}P_{m,i}(c)\right)^{1/5}}{\sum_{c' \in \{C, H, E\}} \left(\prod_{m=1}^{5}P_{m,i}(c')\right)^{1/5}}$$

### 4.2 Mathematical Comparison: Geometric vs. Arithmetic Aggregation

- **Arithmetic Opinion Pooling (Incorrect Prior Assumption):**
  $$P_{\mathrm{arithmetic}}(c) = \frac{1}{5} \sum_{m=1}^{5} P_m(c)$$
- **Logarithmic Opinion Pooling / Normalized Geometric Mean (Actual S4PRED Implementation):**
  $$P_{\mathrm{ensemble}}(c) = \frac{\left(\prod_{m=1}^{5}P_m(c)\right)^{1/5}}{\sum_{c'} \left(\prod_{m=1}^{5}P_m(c')\right)^{1/5}}$$

**Key Theoretical Consequence:**
In logarithmic opinion pooling, if any single model assigns near-zero probability to a state, that state's ensemble probability is heavily penalized (multiplicative veto property). In contrast, arithmetic pooling allows a single confident model to outweigh unconfident ones. S4PRED enforces consensus through normalized geometric aggregation.

---

## 5. Deep Dive: Confidence Representation and Output Formats

### 5.1 Distinction Between `.ss2` and `.horiz` Formats

In `run_model.py`, S4PRED generates two complementary output formats:

1. **Continuous Probability File (`.ss2`):**
   - Contains 3 floating-point columns for each residue $i$: $P_{C, i}$, $P_{H, i}$, and $P_{E, i}$.
   - These are the full continuous ensemble probabilities where $P_{C,i} + P_{H,i} + P_{E,i} = 1.0$.
   - These vectors contain complete distributional uncertainty and will be stored in IPDP-2's `CandidateSecondaryStructurePrediction.residue_annotations`.

2. **Horizontal Summary File (`.horiz`):**
   - Displays sequence alignment and predicted states alongside an integer confidence character for terminal/text visualization.
   - For each residue $i$, the confidence digit is computed as:
     $$\text{Confidence}_i = \min\left(9, \left\lfloor 10 \max\left(P_{\mathrm{ensemble}, i}(C), P_{\mathrm{ensemble}, i}(H), P_{\mathrm{ensemble}, i}(E)\right) \right\rfloor\right)$$

### 5.2 Mathematical Worked Example of Confidence Digits

| Residue Probability Vector $[P_C, P_H, P_E]$ | Winning Class | $\max(P)$ | $10 \times \max(P)$ | Integer Confidence $\lfloor 10 \max(P) \rfloor$ | Notes |
| :---: | :---: | :---: | :---: | :---: | :--- |
| $[0.05, 0.92, 0.03]$ | **H** | 0.92 | 9.20 | **9** | Strong prediction |
| $[0.10, 0.85, 0.05]$ | **H** | 0.85 | 8.50 | **8** | Confident prediction |
| $[0.20, 0.58, 0.22]$ | **H** | 0.58 | 5.80 | **5** | Moderate certainty |
| $[0.34, 0.35, 0.31]$ | **H** | 0.35 | 3.50 | **3** | Near-uniform uncertainty |

### 5.3 Critical Distinctions and Scientific Invariants

1. **Not a Margin:** The confidence digit is **not** the margin between top two classes ($P_{(1)} - P_{(2)}$). For instance, if probabilities are $[0.49, 0.51, 0.00]$, the margin is only $0.02$, but the `.horiz` confidence digit is $\lfloor 10 \times 0.51 \rfloor = 5$.
2. **Not Experimentally Calibrated:** The value reflects the model's uncalibrated softmax peak sharpness. It is not an experimental or thermodynamic folding probability.
3. **No Loss of Precision in Storage:** IPDP-2 data models will retain full continuous probabilities $P_C, P_H, P_E$ to preserve full information for downstream filtering and analysis.

---

## 6. Nuanced Windows Compatibility Assessment

To adhere to rigorous factual verification:

| Dimension | Documented Fact | Assessment for IPDP-2 |
| :--- | :--- | :--- |
| **Officially Documented OS** | Linux, macOS | The UCL PSIPRED group developed and documented S4PRED on Unix-like platforms. Windows is not explicitly listed in `README.md`. |
| **Expected Compatibility** | Pure PyTorch (Python 3.7+, PyTorch 1.5.1+, Biopython) | S4PRED relies on standard `torch.nn` modules (`GRU`, `Linear`, `Embedding`) without custom compiled C/C++ CUDA extensions or POSIX syscalls. Thus, cross-platform execution on Windows is theoretically expected. |
| **Workstation Reality** | Windows 11 Pro, Python 3.13.14, PyTorch 2.11.0+cpu | **Live inference has NOT yet been tested or verified on this Windows 11 machine.** Universal compatibility cannot be asserted until real CPU inference is executed during an approved implementation phase. |
| **PyTorch Checkpoint Loading** | Weights saved under PyTorch 1.x | PyTorch 2.6+ defaults to `weights_only=True` in `torch.load`. If S4PRED checkpoints contain pickled object references, `torch.load(..., weights_only=False)` or explicit unpickler whitelisting may be required. |

---

## 7. Open Source Licensing Context (GNU GPL-3.0)

- **License Type:** S4PRED is licensed under the **GNU General Public License v3.0 (GPL-3.0)**.
- **Copyleft Scope:** Under GPL-3.0, anyone who distributes modified or derivative software based on GPL-3.0 code must make the complete source code available under GPL-3.0 terms.
- **Integration Implications for IPDP-2:**
  - If S4PRED code is directly embedded into the IPDP-2 codebase and distributed to external parties, IPDP-2 would be governed by GPL-3.0 terms.
  - If IPDP-2 uses an isolated subprocess boundary (e.g. executing S4PRED via a separate CLI wrapper) or provides swappable predictor backends (e.g. an MIT-licensed PLM secondary structure head), the architecture remains flexible.
- **Legal Disclaimer:**
  This assessment reflects technical and architectural analysis of open-source license terms and does not constitute formal legal counsel or legal guarantees.

---

## 8. Final Predictor Selection & Architecture Summary

```
========================================================================================
                              IPDP-2 Secondary Structure Pipeline
========================================================================================

Target PDB Backbone ───────────► [Biotite P-SEA Assigner] (Native in .venv, < 2 ms)
                                          │
                                          ▼
                                Ground-Truth SSE Labels (t_i in {H, E, C})
                                          │
                                          ├────────────────────────┐
                                          ▼                        ▼
Candidate Sequence (Inverse Design) ──► [S4PRED Ensemble]    [SecondaryStructureEvaluator]
                                      (5 AWD-GRU models)           │
                                          │                        ├── Q3 Target Agreement
                                          ▼                        ├── Class Precision/Recall/F1
                              Continuous Probabilities (.ss2)      ├── 3x3 Confusion Matrix
                              Normalized Geometric Mean            └── Residue Coverage
                              Confidence = floor(10 * max(P))
========================================================================================
```

1. **Selected Predictor:** **S4PRED (Local PyTorch 5-model AWD-GRU Ensemble)**
   - Single-sequence input (zero BLAST, zero multi-gigabyte databases).
   - 5 checkpoints totaling ~430 MB uncompressed.
   - Normalized geometric aggregation: $P_{\mathrm{ensemble}}(c) = \frac{\left(\prod_{m=1}^{5}P_m(c)\right)^{1/5}}{\sum_{c'} \left(\prod_{m=1}^{5}P_m(c')\right)^{1/5}}$.
   - Confidence digit: $\lfloor 10 \max(P) \rfloor$ (with continuous probabilities preserved).
2. **Selected Assigner:** **Biotite P-SEA (`annotate_sse`)**
   - Native in `.venv` (Biopython / Biotite already verified).
   - Resolves target PDB coordinates into ground-truth secondary structure in < 2 ms.
3. **Decoupled Architecture:** Strict separation between sequence-predicted SSE and structure-assigned SSE.

---

## 9. Git Repository State

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (synced with remote)
- **Staged Files:** **0 files staged** (`git diff --cached` is empty).
- **Commits / Pushes:** **0 commits, 0 pushes executed**.
- All existing modified and untracked files are strictly preserved.

---

## 10. Stopping Condition

Phase 6C.1.2 is strictly documentation-only.
- **No production code or test code was modified.**
- **No dependencies or model weights were installed or downloaded.**
- **S4PRED has NOT been implemented.**
- **Phase 6C.2 has NOT been started.**
- **Execution has stopped to await user review and explicit authorization.**
