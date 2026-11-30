# Phase 6B.2: Scientific Definition Clarification and Alignment Audit

**Project:** IPDP-2 (Integrated Protein Design Pipeline)  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Type:** **Focused READ-ONLY Scientific and Mathematical Verification**

---

## 1. Exact Files Inspected

The following source, model, API, and test files were directly inspected:

- [`sequence_validation/evaluator.py`](file:///d:/IPDP-2/sequence_validation/evaluator.py) (Lines 199–362: `align_to_reference`; Lines 534–663: `evaluate_batch`)
- [`sequence_validation/models.py`](file:///d:/IPDP-2/sequence_validation/models.py) (Data models: `AlignmentResult`, `SubstitutionDetail`, `CollectionPositionFrequency`, `SequenceEvaluationBatchResult`)
- [`sequence_validation/exceptions.py`](file:///d:/IPDP-2/sequence_validation/exceptions.py)
- [`input_processing/models.py`](file:///d:/IPDP-2/input_processing/models.py) (`ResidueMapping`, `ResidueIdentifier`)
- [`input_processing/residue_mapper.py`](file:///d:/IPDP-2/input_processing/residue_mapper.py) (`ResidueMapper`)
- [`backend/api/evaluation.py`](file:///d:/IPDP-2/backend/api/evaluation.py)
- [`backend/main.py`](file:///d:/IPDP-2/backend/main.py)
- [`scripts/validate_phase_6b_real_evaluation.py`](file:///d:/IPDP-2/scripts/validate_phase_6b_real_evaluation.py)
- [`tests/evaluation/test_sequence_validation.py`](file:///d:/IPDP-2/tests/evaluation/test_sequence_validation.py)
- [`tests/evaluation/test_reference_comparison.py`](file:///d:/IPDP-2/tests/evaluation/test_reference_comparison.py)
- [`tests/evaluation/test_amino_acid_composition.py`](file:///d:/IPDP-2/tests/evaluation/test_amino_acid_composition.py)
- [`tests/evaluation/test_physicochemical_properties.py`](file:///d:/IPDP-2/tests/evaluation/test_physicochemical_properties.py)
- [`tests/evaluation/test_score_preservation_and_provenance.py`](file:///d:/IPDP-2/tests/evaluation/test_score_preservation_and_provenance.py)
- [`tests/evaluation/test_evaluation_data_model.py`](file:///d:/IPDP-2/tests/evaluation/test_evaluation_data_model.py)
- [`tests/evaluation/test_evaluation_api.py`](file:///d:/IPDP-2/tests/evaluation/test_evaluation_api.py)

---

## 2. Sequence Identity and Alignment Denominator Audit

### 2.1 Actual Code Implementation
Source: [`sequence_validation/evaluator.py`](file:///d:/IPDP-2/sequence_validation/evaluator.py#L344-L354)

```python
seq_identity = round(matches / ref_len, 4) if ref_len > 0 else 0.0
seq_similarity = round((matches + conservative_subs) / ref_len, 4) if ref_len > 0 else 0.0
coverage = round(aligned_ref_positions / ref_len, 4) if ref_len > 0 else 0.0
```

Where:
- `matches`: Count of aligned columns where $r_i == c_i$ and $r_i \neq \text{'-'}$ and $c_i \neq \text{'-'}$.
- `conservative_subs`: Count of aligned columns where $r_i \neq c_i$, neither is a gap, and $\text{BLOSUM62}(r_i, c_i) > 0.0$.
- `aligned_ref_positions`: Count of columns where $r_i \neq \text{'-'}$ and $c_i \neq \text{'-'}$.
- `ref_len`: Length of the reference sequence $L_{\text{ref}} = \text{len}(\text{ref\_clean})$.

### 2.2 Mathematical Identity Definitions Compared

1. **Definition A — Reference-Normalized Identity ($Identity_{\text{ref}}$):**
   $$Identity_{\text{ref}} = \frac{\text{exact residue matches}}{L_{\text{ref}}} \times 100$$
2. **Definition B — Alignment-Column Identity ($Identity_{\text{alignment}}$):**
   $$Identity_{\text{alignment}} = \frac{\text{exact residue matches}}{\text{aligned residue-residue columns}} \times 100$$
3. **Definition C — Gap-Inclusive Alignment Identity ($Identity_{\text{gap}}$):**
   $$Identity_{\text{gap}} = \frac{\text{exact residue matches}}{\text{all alignment columns (including indels)}} \times 100$$

### 2.3 Six Synthetic Worked Cases

The six required synthetic cases were executed through the actual codebase using Biopython `PairwiseAligner` with `BLOSUM62`, gap open $-10.0$, gap extend $-0.5$:

| Case # | Description | Reference ($L_{\text{ref}}$) | Candidate ($L_{\text{cand}}$) | Aligned Representation | Matches | Residue-Residue Cols | Gap Cols | Total Cols | $Identity_{\text{ref}}$ | $Identity_{\text{alignment}}$ | $Identity_{\text{gap}}$ | Current Code Reports |
| :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | Equal-length substitution | `ACDEF` (5) | `ACGEF` (5) | `ACDEF`<br>`ACGEF` | 4 | 5 | 0 | 5 | **80.00%** | 80.00% | 80.00% | **0.8000 (80.0%)** |
| **2** | Candidate shorter (truncation) | `ACDEF` (5) | `ACD` (3) | `ACDEF`<br>`ACD--` | 3 | 3 | 2 | 5 | **60.00%** | 100.00% | 60.00% | **0.6000 (60.0%)** |
| **3** | Candidate longer (extension) | `ACDEF` (5) | `ACDEFG` (6) | `ACDEF-`<br>`ACDEFG` | 5 | 5 | 1 | 6 | **100.00%** | 100.00% | 83.33% | **1.0000 (100.0%)** |
| **4** | One internal deletion | `ACDEF` (5) | `ACEF` (4) | `ACDEF`<br>`AC-EF` | 4 | 4 | 1 | 5 | **80.00%** | 100.00% | 80.00% | **0.8000 (80.0%)** |
| **5** | One internal insertion | `ACDEF` (5) | `ACDGEF` (6) | `ACD-EF`<br>`ACDGEF` | 5 | 5 | 1 | 6 | **100.00%** | 100.00% | 83.33% | **1.0000 (100.0%)** |
| **6** | Multiple indels | `ACDEFGH` (7) | `ADEFGI` (6) | `ACDEFGH`<br>`A-DEFGI` | 5 | 6 | 1 | 7 | **71.43%** | 83.33% | 71.43% | **0.7143 (71.43%)** |

### 2.4 Scientific Finding on Identity
- **Exact Metric Reported:** The current implementation strictly reports **Definition A: Reference-Normalized Identity ($Identity_{\text{ref}}$)**.
- **Scientific Rationale:** For inverse folding where candidates are designed to match a target scaffold, $Identity_{\text{ref}}$ reflects sequence recovery relative to the native backbone.
- **Scientific Limitation:** Notice Cases 3 and 5: When a candidate has an insertion or extension, $Identity_{\text{ref}} = 100.0\%$ because all 5 native reference residues are matched, even though the sequences are not identical. In conventional bioinformatics (e.g. BLAST, EMBOSS needle), sequence identity includes gap columns ($Identity_{\text{gap}}$) so that insertions decrease global identity.
- **Recommendation (Do not implement now):** Retain `sequence_identity` as $Identity_{\text{ref}}$, but add an explicit field `alignment_identity` ($Identity_{\text{gap}} = \frac{\text{matches}}{\text{total\_cols}}$) in `AlignmentResult` in a future phase so that users have both native structural sequence recovery and global alignment identity.

---

## 3. Multiple Optimal Alignment Handling Audit

### 3.1 PairwiseAligner Configuration
Source: [`sequence_validation/evaluator.py`](file:///d:/IPDP-2/sequence_validation/evaluator.py#L42-L50)
- `aligner.mode = "global"` (Needleman-Wunsch equivalent)
- `aligner.substitution_matrix = "BLOSUM62"`
- `aligner.open_gap_score = -10.0`
- `aligner.extend_gap_score = -0.5`
- Traceback selection: `top_aln = alignments[0]`

### 3.2 Co-Optimal Alignments and Residue Mapping Ambiguity
When indel events occur in repetitive, homopolymeric, or symmetric sequence regions, dynamic programming yields multiple distinct traceback alignments with **identical maximal alignment scores**.

#### Synthetic Example 1: Homopolymer Deletion
- Reference: `ref = "AAA"` ($L=3$), Candidate: `cand = "AA"` ($L=2$)
- Biopython produces **3 co-optimal alignments**, all with score `-2.0`:
  - **Alignment 0:** `target: -AA`, `query: AAA` $\implies$ Deletion at sequence index 0.
  - **Alignment 1:** `target: A-A`, `query: AAA` $\implies$ Deletion at sequence index 1.
  - **Alignment 2:** `target: AA-`, `query: AAA` $\implies$ Deletion at sequence index 2.
- **Impact on PDB Residue Mapping:** If reference positions correspond to PDB residues 10, 11, 12:
  - Alignment 0 maps the deletion to `PDB 10`.
  - Alignment 1 maps the deletion to `PDB 11`.
  - Alignment 2 maps the deletion to `PDB 12`.
  Arbitrarily picking `alignments[0]` assigns the deletion to `PDB 10` solely because of Biopython's internal traceback direction.

#### Synthetic Example 2: Symmetric Motif Deletion
- Reference: `ref = "AKLKA"` ($L=5$), Candidate: `cand = "AKA"` ($L=3$)
- Biopython produces **2 co-optimal alignments**, both with score `+2.5`:
  - **Alignment 0:**
    ```text
    ref:  A K L K A
    cand: A - - K A
    ```
    Reports: Deletion of Lys 2 and Leu 3; Lys 4 is matched.
  - **Alignment 1:**
    ```text
    ref:  A K L K A
    cand: A K - - A
    ```
    Reports: Deletion of Leu 3 and Lys 4; Lys 2 is matched.
- **Impact on PDB Residue Mapping:** If Lys 2 is at catalytic site PDB 102 and Lys 4 is surface PDB 104, Alignment 0 claims the active site Lys 102 was deleted, while Alignment 1 claims surface Lys 104 was deleted.

### 3.3 Sufficiency Evaluation and Strategy Recommendation
- **Finding:** Selecting `alignments[0]` is **insufficient for unambiguous mutation-to-PDB mapping** when indel events occur in repetitive regions.
- **Current Mitigation in Project:** For baseline inverse folding (ProteinSolver, ProteinMPNN, ESM-IF1), candidates are strictly generated to match target length without indels ($L_{\text{cand}} = L_{\text{ref}}$). For ungapped alignments, co-optimal alignments do not occur.
- **Recommended Future Strategy (Do not implement now):**
  1. Inspect `len(alignments)` from `PairwiseAligner`.
  2. If `len(alignments) > 1`, set a boolean flag `is_alignment_ambiguous = True` and record `co_optimal_count = len(alignments)` in `AlignmentResult.alignment_metadata`.
  3. Mark any mutation or indel that differs across optimal alignments with `is_ambiguous = True` in `SubstitutionDetail` / `DeletionDetail`.

---

## 4. Population Diversity for Unequal-Length Sequences Audit

### 4.1 Actual Code Implementation
Source: [`sequence_validation/evaluator.py`](file:///d:/IPDP-2/sequence_validation/evaluator.py#L585-L603)

```python
collection_diversity: Optional[float] = None
unique_list = list(unique_sequences)
if len(unique_list) > 1:
    divergence_sum = 0.0
    pair_count = 0
    for i in range(len(unique_list)):
        for j in range(i + 1, len(unique_list)):
            s1 = unique_list[i]
            s2 = unique_list[j]
            max_len = max(len(s1), len(s2))
            if max_len > 0:
                min_len = min(len(s1), len(s2))
                diff = sum(1 for k in range(min_len) if s1[k] != s2[k]) + abs(len(s1) - len(s2))
                divergence_sum += diff / max_len
                pair_count += 1
    if pair_count > 0:
        collection_diversity = round(divergence_sum / pair_count, 4)
elif len(unique_list) == 1:
    collection_diversity = 0.0
```

### 4.2 Behavior Across Corner Cases
- **Exclusion of Invalid Candidates:** Validated. Only `valid_evaluations` populate `unique_sequences`.
- **Deduplication:** Validated. Deduplicated via set `unique_sequences = {e.sequence for e in valid_evaluations}`.
- **$N_{\text{unique}} = 0$:** Returns `collection_diversity = None`.
- **$N_{\text{unique}} = 1$:** Returns `collection_diversity = 0.0`.
- **$N_{\text{unique}} > 1$:** Evaluates all $\binom{N}{2}$ distinct unordered pairs $(i < j)$.

### 4.3 Comparison of Three Diversity Approaches on Synthetic Pairs

1. **Approach A (Equal-length normalized Hamming distance):**
   $$D_{ij} = \frac{\text{HammingDist}(s_i, s_j)}{L}$$
2. **Approach B (Global-alignment normalized distance):**
   $$D_{ij} = 1 - \frac{\text{exact matches in alignment}}{\text{all alignment columns}}$$
3. **Approach C (Current implementation: unaligned positional difference with length penalty):**
   $$D_{ij} = \frac{\sum_{k=0}^{\min(L_1, L_2)-1} \mathbb{I}(s_{1,k} \neq s_{2,k}) + |L_1 - L_2|}{\max(L_1, L_2)}$$

#### Three Synthetic Test Pairs:

| Pair # | Description | Sequence 1 ($s_1$) | Sequence 2 ($s_2$) | Approach A | Approach B (Alignment) | Approach C (Current Code) |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: |
| **1** | Equal length, 1 substitution | `ACDEF` ($L=5$) | `ACGEF` ($L=5$) | 0.2000 (1/5) | 0.2000 (1/5) | **0.2000 (1/5)** |
| **2** | Terminal truncation | `ACDEF` ($L=5$) | `ACD` ($L=3$) | Undefined ($L_1 \neq L_2$) | 0.4000 (2/5) | **0.4000 (2/5)** |
| **3** | Single internal deletion | `ACDEF` ($L=5$) | `ADEF` ($L=4$) | Undefined ($L_1 \neq L_2$) | 0.2000 (1/5) | **0.8000 (4/5)** |

### 4.4 Scientific Finding on Diversity
- In Pair 3, $s_2$ (`ADEF`) is identical to $s_1$ (`ACDEF`) except for the deletion of `C`.
- Under global alignment (Approach B), the divergence is $1/5 = 0.2000$.
- Under the current code (Approach C), character-by-character comparison without alignment causes an **unaligned phase shift**:
  - $k=0: \text{A} == \text{A}$ (0)
  - $k=1: \text{C} \neq \text{D}$ (+1)
  - $k=2: \text{D} \neq \text{E}$ (+1)
  - $k=3: \text{E} \neq \text{F}$ (+1)
  - Length difference $|5 - 4| = 1$ (+1)
  - Total diff = $4 \implies 4/5 = 0.8000$ (80% divergence!).
- **Scientific Impact:** For our current inverse-folding models, all candidates have identical lengths equal to the target backbone ($L_{\text{cand}} = L_{\text{ref}}$). For equal lengths, Approach C is identical to Approach A and executes in $\mathcal{O}(L)$ without dynamic programming. However, if indel designs are introduced in the future, Approach C overestimates divergence.
- **Recommended Strategy (Do not implement now):** Document that current diversity is **unaligned positional Hamming divergence**. If indel design is supported in later phases, migrate to pairwise alignment distance (Approach B).

---

## 5. Positional Frequency and Shannon Entropy Audit

### 5.1 Actual Code Implementation
Source: [`sequence_validation/evaluator.py`](file:///d:/IPDP-2/sequence_validation/evaluator.py#L535-L583)

```python
lengths = {e.sequence_length for e in valid_evaluations}
if len(lengths) == 1:
    L = lengths.pop()
    for pos in range(L):
        pos_residues = [e.sequence[pos] for e in valid_evaluations]
        counter = Counter(pos_residues)
        freqs = {aa: round(counter.get(aa, 0) / valid_count, 4) for aa in CANONICAL_ALPHABET_ORDER}
        consensus_aa, _ = counter.most_common(1)[0]
        entropy = 0.0
        for p in freqs.values():
            if p > 0.0:
                entropy -= p * math.log2(p)
```

### 5.2 Mathematical Definitions
- **Positional Frequency:**
  $$f(a, p) = \frac{n(a, p)}{N_{\text{valid}}}$$
  - $n(a, p)$: Count of valid candidate sequences with amino acid $a$ at position $p$.
  - Denominator $N_p = N_{\text{valid}}$: Total count of valid candidates.
  - State space: Canonical 20 amino acids $\mathcal{A}_{\text{canonical}}$. If an amino acid does not appear, $f(a, p) = 0.0$.
- **Positional Shannon Entropy:**
  $$H(p) = -\sum_{a \in \mathcal{A}, f(a, p) > 0} f(a, p) \log_2 f(a, p)$$
  - Logarithm base: 2 (measured in bits).
  - Minimum entropy: $H_{\min} = 0.0$ bits (100% conserved position).
  - Maximum entropy: $H_{\max} = \log_2(20) \approx 4.3219$ bits (uniform distribution of all 20 amino acids).
- **Consensus Sequence:** $\text{consensus}(p) = \arg\max_{a} n(a, p)$.
  - Tie-breaking: Python's `Counter.most_common(1)[0]` deterministically breaks ties in order of first appearance in the sequence list.

### 5.3 Worked Example on a 4-Sequence Collection

Collection:
- `s1 = "AAA"` ($L=3$)
- `s2 = "ACA"` ($L=3$)
- `s3 = "ADA"` ($L=3$)
- `s4 = "AA"` ($L=2$, shorter sequence)

#### Behavior in Current Code:
- `lengths = {2, 3}`. Because `len(lengths) == 2 \neq 1`, the code enters no loop and returns `position_wise_frequencies = []`.

#### Worked Frequency Table if Reference-Aligned (`ref = "AAA"`):
- `s1` aligned: `A A A`
- `s2` aligned: `A C A`
- `s3` aligned: `A D A`
- `s4` aligned: `A A -` (terminal deletion)

| Position $p$ | Ref AA | Candidate Residues | Counts ($n$) | Proportions ($f$) | Consensus | Shannon Entropy $H(p)$ |
| :---: | :---: | :---: | :--- | :--- | :---: | :---: |
| **0** | `A` | `A, A, A, A` | $\text{A}: 4$ ($N_0 = 4$) | $f(\text{A}) = 1.0000$ | `A` | $H(0) = -1.0 \log_2(1.0) = \mathbf{0.0000\text{ bits}}$ |
| **1** | `A` | `A, C, D, A` | $\text{A}: 2, \text{C}: 1, \text{D}: 1$ ($N_1 = 4$) | $f(\text{A}) = 0.50, f(\text{C}) = 0.25, f(\text{D}) = 0.25$ | `A` | $H(1) = -[0.5(-1) + 2(0.25)(-2)] = \mathbf{1.5000\text{ bits}}$ |
| **2** | `A` | `A, A, A, -` | $\text{A}: 3, \text{gap}: 1$ | If gap excluded ($N_2=3$): $f(\text{A}) = 1.0$<br>If gap counted ($N_2=4$): $f(\text{A}) = 0.75, f(\text{gap}) = 0.25$ | `A` | Excluded: $0.0\text{ bits}$<br>Counted: $-[0.75\log_2 0.75 + 0.25\log_2 0.25] = \mathbf{0.8113\text{ bits}}$ |

### 5.4 Scientific Evaluation
- **Current Behavior Justification:** Returning `[]` when candidate lengths are unequal is scientifically safe because unaligned positional indexing causes phase-shifted nonsense columns.
- **Scientific Limitation:** If 99 candidates have $L=20$ and 1 candidate has $L=19$, all positional statistics are suppressed.
- **Recommended Strategy (Do not implement now):** In Phase 6E/6H, implement reference-scaffold-anchored positional frequencies using each candidate's `AlignmentResult` against the reference PDB backbone, treating deletions as gap state `'-'`.

---

## 6. PDB Mapping Ambiguity Audit

### 6.1 Coordinate Systems Compared

| Coordinate System | Type / Domain | Example | Semantics |
| :--- | :--- | :--- | :--- |
| **Zero-based sequence position** | Integer $[0, L-1]$ | `ref_index = 0` | Array offset in computational sequence string. |
| **One-based biological position** | Integer $[1, L]$ | `pos = 1` | Standard biochemical / UniProt sequence index. |
| **PDB residue number (`resseq`)** | Integer (any integer) | `pdb_resseq = 101`, `-4` | Crystallographic author residue number in PDB file. Can start anywhere, contain gaps. |
| **PDB insertion code (`icode`)** | String char (`" "`, `"A"`, `"B"`) | `pdb_icode = "A"` | Suffix used when residues are inserted without renumbering (e.g. `52A`). |
| **PDB chain identifier** | String char (`"A"`, `"B"`) | `chain_id = "A"` | Identifies polypeptide chain within the structure. |

### 6.2 Synthetic PDB Mapping Cases

```text
Sequence Index:     0    1    2    3    4    5
Target Amino Acid:  M    A    C    D    E    F
PDB Residue Number: 101  102  102  105  106  107
PDB Insertion Code: ' '  ' '  'A'  ' '  ' '  ' '
PDB Chain ID:       A    A    A    A    A    A
PDB Status:         ATOM ATOM ATOM ATOM ATOM GAP
```

- Position 0 (`M`): Mapped to `A:MET:101`.
- Position 1 (`A`): Mapped to `A:ALA:102`.
- Position 2 (`C`): Mapped to `A:CYS:102^A` (insertion code).
- Gap between 102 and 105: Discontinuous PDB numbering (residues 103, 104 not modeled).
- Position 5 (`F`): Unresolved coordinate / missing atom mapping.

### 6.3 PDB Mutation Assignment Under Ambiguous Alignment
- **Question:** Can an ambiguous sequence alignment assign a mutation to the wrong PDB residue?
- **Answer:** **Yes.**
- **Demonstration:**
  Suppose reference sequence has `A101 - A102` in Chain A.
  Design sequence has a single alanine: `cand = "A"`.
  - Alignment 1: aligns to `A101`; marks `A102` deleted.
  - Alignment 2: aligns to `A102`; marks `A101` deleted.
  If the evaluator arbitrarily chooses Alignment 1, it outputs `"Deletion of ALA 102"`. If it chooses Alignment 2, it outputs `"Deletion of ALA 101"`.
- **Finding:** Sequence-based pairwise alignment alone cannot determine which physical backbone position was deleted without 3D structural superposition.

---

## 7. Final Scientific Recommendations

| Metric | Current Implementation | Scientific Limitation | Recommended Definition | Classification |
| :--- | :--- | :--- | :--- | :--- |
| **Sequence Identity** | $Identity_{\text{ref}} = \frac{\text{matches}}{L_{\text{ref}}}$ | Candidates with insertions can report 100% identity to reference. | Retain as `reference_identity`; add `alignment_identity` ($Identity_{\text{gap}} = \frac{\text{matches}}{\text{total\_cols}}$). | **Acceptable with documentation clarification** |
| **Sequence Similarity** | $\frac{\text{matches} + \text{conservative\_subs}}{L_{\text{ref}}}$ | Denominator is $L_{\text{ref}}$. Insertions do not penalize similarity. | Retain as `reference_similarity`; add `alignment_similarity`. | **Acceptable with documentation clarification** |
| **Coverage** | $\frac{\text{aligned\_ref\_positions}}{L_{\text{ref}}}$ | Measures only reference sequence coverage, not candidate coverage. | Explicitly document as `reference_coverage`. | **Verified and acceptable** |
| **Mutation Mapping** | 1-to-1 mapping via `ResidueMapper` from first alignment (`alignments[0]`). | Indels in repetitive regions can assign mutations to ambiguous PDB residues. | Flag co-optimal alignments in `alignment_metadata` when `len(alignments) > 1`. | **Acceptable with documentation clarification** |
| **Collection Diversity** | Unaligned positional Hamming distance with terminal length penalty. | Internal indels cause phase shift, overestimating divergence. | Accurate for equal-length inverse-folding designs. For indel designs, use global alignment distance. | **Acceptable with documentation clarification** |
| **Positional Frequency** | $\frac{n(a, p)}{N_{\text{valid}}}$; returns `[]` if lengths differ. | Entire frequency matrix is suppressed if a single candidate has an indel. | Safe for current equal-length models; in Phase 6E, add reference-anchored frequency matrix. | **Acceptable with documentation clarification** |
| **Consensus Sequence** | Modal amino acid at position $p$; tie-break by first encounter. | Tie-breaking depends on candidate order. | Deterministic; document tie-breaking convention. | **Verified and acceptable** |
| **Shannon Entropy** | $-\sum f \log_2 f$ in bits across 20 amino acids. | Gaps currently not counted (frequencies only computed for uniform length). | Exact and rigorous. Document $H_{\max} \approx 4.3219$ bits. | **Verified and acceptable** |

---

## 8. Regression and Git Safety Audit

### 8.1 Focused Test Execution
Command executed: `.venv\Scripts\python.exe -m pytest tests/evaluation tests/input_processing tests/orchestration`

```text
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.6.0
rootdir: D:\IPDP-2
plugins: anyio-4.9.0
collected 143 items

tests\evaluation\test_amino_acid_composition.py ....                     [  2%]
tests\evaluation\test_evaluation_api.py .....                            [  6%]
tests\evaluation\test_evaluation_data_model.py ..                        [  7%]
tests\evaluation\test_physicochemical_properties.py .....                [ 11%]
tests\evaluation\test_reference_comparison.py ..........                 [ 18%]
tests\evaluation\test_score_preservation_and_provenance.py ..            [ 19%]
tests\evaluation\test_sequence_validation.py ............                [ 27%]
tests\input_processing\test_backbone_extractor.py ...                    [ 30%]
tests\input_processing\test_backbone_validator.py .....                  [ 33%]
tests\input_processing\test_chain_selector.py ......                     [ 37%]
tests\input_processing\test_pdb_parser.py ......                         [ 41%]
tests\input_processing\test_preprocessing.py .........                   [ 48%]
tests\input_processing\test_residue_mapper.py .                          [ 48%]
tests\input_processing\test_sequence_extractor.py ..                     [ 50%]
tests\orchestration\test_aggregation_validation.py ......                [ 54%]
tests\orchestration\test_candidate_aggregator.py ..                      [ 55%]
tests\orchestration\test_checkpoint_resolution.py .........              [ 62%]
tests\orchestration\test_compatibility.py ...                            [ 64%]
tests\orchestration\test_deduplication.py .......                        [ 69%]
tests\orchestration\test_error_handling.py .....                         [ 72%]
tests\orchestration\test_execution.py .....                              [ 76%]
tests\orchestration\test_lazy_loading.py ....                            [ 79%]
tests\orchestration\test_model_selection.py ........                     [ 84%]
tests\orchestration\test_provenance_merging.py ...                       [ 86%]
tests\orchestration\test_sequence_normalization.py ...................   [100%]

============================= 143 passed in 3.23s =============================
```

- **Exact Passing Tests:** 143
- **Exact Failed Tests:** 0

### 8.2 Git Status Audit
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Files:** **0 files staged** (`git diff --cached` is empty).
- **Commits / Pushes:** **0 commits, 0 pushes executed**.
- **Working Tree:** All existing modified and untracked files are preserved.

---

## 9. Final Recommendation for Progression

- **Does Phase 6B require immediate code corrections before Phase 6C?**
  **NO.**
  The current implementation is 100% mathematically consistent and valid for the core operational domain of IPDP-2 (where inverse-folding baseline models generate sequences of the exact target backbone length). The scientific nuances identified above (co-optimal alignment tie-breaking and unaligned diversity on indels) only manifest on indel designs, which are not produced by the current baseline generators.
- **Progression Recommendation:**
  **Recommend proceeding directly to Phase 6C (Structural Comparison Engine & Target SS Extraction)** with the documented clarifications preserved in this audit report.

---

## 10. Stopping Condition

The Phase 6B.2 audit is complete.
- **No production code or test code was modified.**
- **No dependencies were installed.**
- **No Git commits or pushes were executed.**
- **Phase 6C has NOT been started.**
- **Execution has stopped to await user review and explicit authorization.**
