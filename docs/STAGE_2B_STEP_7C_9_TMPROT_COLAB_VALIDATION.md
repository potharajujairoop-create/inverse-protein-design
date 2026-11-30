# Stage 2B – Step 7C-9: TmProt Isolated Google Colab Runtime Validation Guide

**Document Version:** 2.4 (Pre-Execution Correctness Corrections — Step 7C-9F)  
**Status:** Validated Notebook Prepared (Pending Manual Google Colab Execution)  
**Date:** 2026-11-13  
**Notebook Path:** [`notebooks/tmprot_runtime_validation.ipynb`](file:///d:/IPDP-2/notebooks/tmprot_runtime_validation.ipynb)  

---

## 1. Operational Overview & Environment Scope

Following the architectural discovery (Step 7C), source closing (Steps 7C-4, 7C-5), tensor verification (Step 7C-6), compatibility analysis (Step 7C-7), runtime feasibility preflight (Step 7C-8), and Step 7C-9D/9E verification, Step 7C-9F incorporates essential pre-execution corrections to [`notebooks/tmprot_runtime_validation.ipynb`](file:///d:/IPDP-2/notebooks/tmprot_runtime_validation.ipynb).

### Important: Environment Baseline Distinction
- **Upstream Baseline Environment:** Python 3.11, PyTorch 2.5.1, Transformers 4.47.1, PEFT 0.13.2.
- **Active Google Colab Standard Environment:** Python 3.12 (e.g. 3.12.13), with NVIDIA CUDA GPU accelerator.
- **Run Objective:** Documented **Python 3.12 compatibility-validation run**. This run evaluates whether the pinned PyTorch 2.5.1 + Transformers 4.47.1 + PEFT 0.13.2 model stack reliably executes inference under Python 3.12 in Colab; it does **not** claim an exact environment reproduction of the upstream Python 3.11 environment.

> [!IMPORTANT]
> **Status Distinction: Preparation vs. Execution**  
> This step prepares and statically verifies the structure, cell hierarchy, device-consistent tensor comparison, CUDA synchronization timing, pre-cached model-loading timing semantics, and Python 3.12 environment gates of the validation notebook. It does **not** claim that runtime validation has passed. Runtime validation is considered passed only after the notebook is manually uploaded to Google Colab, executed on an allocated NVIDIA GPU, and its outputs are verified.

---

## 2. Upstream Pinned References & Integrity Baselines

The notebook is pinned to immutable upstream commits and revisions:

* **Base Model:** `facebook/esm2_t33_650M_UR50D`  
  * **Hugging Face Commit SHA:** `08e4846e537177426273712802403f7ba8261b6c`
* **LoRA Adapter Checkpoint:** `loschmidt/TmProt` (directory: `tmprot-1.0/src/tmprot/model/`)  
  * **GitHub Commit SHA:** `02d4c12b39ffae8a6cde64a401210390ea9cb23f`
* **Adapter Asset Verification Targets:**
  * `adapter_config.json`: **706 bytes**, Git blob SHA-1: `e9439755405aeea96390e6f3e53ca217dd7c8afb`
  * `adapter_model.safetensors`: **7,605,796 bytes**, Git blob SHA-1: `3fe503145fd2a74dce7fc3d5b17aabd518b61138`
* **Tested Software Stack:**
  * `python==3.12` (Colab runtime)
  * `torch==2.5.1+cu121` (via official PyTorch wheel index `https://download.pytorch.org/whl/cu121` — confirmed available for Python 3.12 Linux x86_64: `torch-2.5.1+cu121-cp312-cp312-linux_x86_64.whl`)
  * `transformers==4.47.1` (requires Python $\ge 3.9$)
  * `peft==0.13.2` (requires Python $\ge 3.8$)
  * `safetensors>=0.4.5` (requires Python $\ge 3.10$, fully quoted to prevent shell redirection)
  * `biopython>=1.81` (requires Python $\ge 3.10$)
  * `click>=8.0` (requires Python $\ge 3.10$)

---

## 3. Step-by-Step Google Colab Execution Guide

### Step 3.1: Open Notebook in Google Colab
1. Navigate to [Google Colab](https://colab.research.google.com/).
2. Select **Upload** and upload `notebooks/tmprot_runtime_validation.ipynb` from your local workspace `D:\IPDP-2\notebooks\`.

### Step 3.2: Allocate GPU Hardware Accelerator
1. In the Colab menu, navigate to **Runtime** $\to$ **Change runtime type**.
2. Under **Hardware accelerator**, select **T4 GPU** (or A100 GPU if available).
3. Under **GPU type**, select standard. Click **Save**.
4. Connect to the runtime.

### Step 3.3: Execute Cells in Sequential Order
Execute each cell sequentially from top to bottom. Do not skip cells:

1. **Cell 0 (Markdown): Title, Python 3.12 Scope & Licensing Discrepancy Notice**  
   Contains the verbatim copyleft and license notice as well as the Python 3.12 compatibility validation scope note.
2. **Cell 1 (Markdown) & Cell 2 (Code - Pre-Install Environment & Hardware Status Report):**  
   Inspects and reports initial environment status:
   - Asserts Python 3.12 (`sys.version_info[:2] == (3, 12)`).
   - Reports pre-installed PyTorch version and initial CUDA status.
   - Non-blocking: allows proceeding to Cell 4 even if initial pre-installed PyTorch lacks CUDA support.
3. **Cell 3 (Markdown) & Cell 4 (Code - Dependency Pinning & Installation):**  
   Uses IPython `%pip` and fully quoted requirement specifiers to prevent shell redirection:
   ```python
   %pip install --quiet torch==2.5.1+cu121 --index-url https://download.pytorch.org/whl/cu121
   %pip install --quiet "transformers==4.47.1" "peft==0.13.2" "safetensors>=0.4.5" "biopython>=1.81" "click>=8.0"
   ```
   *Action:* If PyTorch is modified/upgraded, select **Runtime** $\to$ **Restart session** before proceeding to Section 3.
4. **Cell 5 (Markdown) & Cell 6 (Code - Post-Restart Dependency Verification & Strict GPU Gate):**  
   Executes before any model download and strictly enforces:
   - `sys.version_info[:2] == (3, 12)`
   - `torch.__version__ == "2.5.1+cu121"`
   - `transformers.__version__ == "4.47.1"`
   - `peft.__version__ == "0.13.2"`
   - `safetensors`, `biopython>=1.81`, and `click>=8.0` versions.
   - `torch.cuda.is_available() is True`: halts with `RuntimeError` if CUDA is unavailable. CPU execution is strictly prohibited.
   - Reports GPU model, CUDA runtime version, total VRAM, and available free VRAM.
5. **Cell 7 (Markdown) & Cell 8 (Code - Retrieve & Verify Pinned Upstream Adapter Assets):**  
   Downloads `adapter_config.json` and `adapter_model.safetensors` from commit `02d4c12b39ffae8a6cde64a401210390ea9cb23f`.  
   Computes Git object blob SHA-1 (`SHA1("blob " + str(size) + "\0" + data)`).  
   Asserts exact sizes (`706 B`, `7,605,796 B`) and exact blob hashes (`e9439755405aeea96390e6f3e53ca217dd7c8afb`, `3fe503145fd2a74dce7fc3d5b17aabd518b61138`).
6. **Cell 9 (Markdown) & Cell 10 (Code - Model Loading & PEFT Classifier Restoration Verification):**  
   - **Pre-Caching Phase:** Pre-downloads tokenizer and base-model weights into the Hugging Face cache outside the timer.
   - **Timed Local Instantiation:** Instantiates tokenizer and model strictly from local files (`local_files_only=True`) and attaches the local adapter checkpoint (`is_local=True, local_files_only=True`), timed with `time.perf_counter()`.
   - Inspects `model.base_model.model.classifier` structure:
     - Confirms module wraps with `peft.utils.other.ModulesToSaveWrapper`.
     - Confirms `wrapper.active_adapter == "default"` and `"default" in wrapper.modules_to_save`.
     - Verifies active classifier shapes: `dense.weight` `[1280, 1280]`, `dense.bias` `[1280]`, `out_proj.weight` `[1, 1280]`, `out_proj.bias` `[1]`.
     - **Tightened Numerical Safetensors Verification:** Detaches and compares all 4 active classifier tensors on CPU against the downloaded `adapter_model.safetensors` using:
       ```python
       torch.allclose(actual.detach().cpu(), expected.detach().cpu(), rtol=0.0, atol=1e-6)
       ```
     - Distinguishes active weights from the base-model randomly-initialized `wrapper.original_module`.
     - Confirms `model.eval()` mode and disabled gradients (`requires_grad = False`).
7. **Cell 11 (Markdown) & Cell 12 (Code - Single-Sequence Controlled Validation):**  
   Evaluates exactly one control sequence: `tmprot_control_gfp_001` (wild-type GFP, 238 amino acids):  
   `MSKGEELFTGVVPILVELDGDVNGHKFSVSGEGEGDATYGKLTLKFICTTGKLPVPWPTLVTTFSYGVQCFSRYPDHMKQHDFFKSAMPEGYVQERTIFFKDDGNYKTRAEVKFEGDTLVNRIELKGIDFKEDGNILGHKLEYNYNSHNVYIMADKQKNGIKVNFKIRHNIEDGSVQLADHYQQNTPIGDGPVLLPDNHYLSTQSALSKDPNEKRDHMVLLEFVTAAGITHGMDELYK`  
   - Enforces 20-canonical amino acid alphabet.
   - Asserts sequence length is exactly 238 residues.
   - Tokenizes with `max_length=512`, `truncation=True`.
   - Asserts token tensor shape `[1, 240]` and confirms `is_truncated is False`.
   - **Strict CUDA Synchronization Timing:** Executes exactly one forward pass under `torch.no_grad()` bounded by CUDA synchronization:
     ```python
     torch.cuda.synchronize()
     t_infer_start = time.perf_counter()
     with torch.no_grad():
         outputs = model(**inputs_cuda)
     torch.cuda.synchronize()
     inference_time_ms = round((time.perf_counter() - t_infer_start) * 1000, 2)
     ```
   - Asserts `outputs.logits.shape == torch.Size([1, 1])`.
   - Extracts raw continuous scalar float `raw_scalar = logits.squeeze().item()` and asserts `math.isfinite(raw_scalar)`.
   - Preserves unrounded precision in `raw_scalar` while providing rounded display formatting in `pred_tm`.
8. **Cell 13 (Markdown) & Cell 14 (Code - Output Metadata & Provenance Container):**  
   Dumps a typed JSON property prediction record matching `backend/schemas/property.py`:
   - `raw_score` preserves full floating-point precision of `raw_scalar`.
   - Records separate timings (`model_load_time_s` vs `inference_time_ms`), environment notes documenting Python 3.12 compatibility validation, and full model provenance.

---

## 4. Expected Output Profile

A successful execution in Google Colab will display output resembling:

```text
============================================================
PRE-INSTALL ENVIRONMENT & HARDWARE STATUS REPORT
============================================================
Python Version: 3.12.13 (or 3.12.x)
PyTorch Initial Version: 2.5.1+cu121 (or pre-installed version)
CUDA Initially Available: True
Detected GPU: Tesla T4 (Compute Capability: (7, 5))
Total GPU Memory: 14.75 GB
[PRE-INSTALL STATUS INSPECTION COMPLETED]

... [Pip Installation & Session Restart if required] ...

============================================================
POST-RESTART DEPENDENCY VERIFICATION & STRICT GPU GATE
============================================================
Python Version: 3.12.13 (or 3.12.x)
PyTorch Version: 2.5.1+cu121
PyTorch CUDA Build Version: 12.1
CUDA Available: True
Transformers Version: 4.47.1
PEFT Version: 0.13.2
Safetensors Version: 0.4.5 (or >=0.4.5)
BioPython Version: 1.83 (or >=1.81)
Click Version: 8.1.7 (or >=8.0)
------------------------------------------------------------
Active Device: cuda:0
GPU Model: Tesla T4
Compute Capability: (7, 5)
CUDA Runtime Version: 12.1
Total VRAM: 14.75 GB
Allocated VRAM: 0.00 GB
Available Free VRAM: 14.75 GB
[POST-RESTART DEPENDENCY VERIFICATION & STRICT GPU GATE PASSED]

============================================================
RETRIEVING & VERIFYING PINNED ADAPTER ASSETS
============================================================
Fetching adapter_config.json...
  File: adapter_config.json
    Size: 706 bytes (Expected: 706)
    Blob SHA-1: e9439755405aeea96390e6f3e53ca217dd7c8afb (Expected: e9439755405aeea96390e6f3e53ca217dd7c8afb)
Fetching adapter_model.safetensors...
  File: adapter_model.safetensors
    Size: 7605796 bytes (Expected: 7605796)
    Blob SHA-1: 3fe503145fd2a74dce7fc3d5b17aabd518b61138 (Expected: 3fe503145fd2a74dce7fc3d5b17aabd518b61138)
[ASSET VERIFICATION PASSED — SIZES AND GIT BLOB SHA-1 VERIFIED]

============================================================
MODEL PRE-CACHING & LOCAL INSTANTIATION
============================================================
Pre-caching tokenizer from facebook/esm2_t33_650M_UR50D (revision 08e4846e537177426273712802403f7ba8261b6c)...
Pre-caching base model weights from facebook/esm2_t33_650M_UR50D (revision 08e4846e537177426273712802403f7ba8261b6c)...
Pre-caching complete. All base model weights reside in local cache.
------------------------------------------------------------
Beginning timed local model instantiation (local_files_only=True)...
Total Model Load Time: ~12.50 seconds (strictly local disk/cache to GPU; network excluded)
Classifier Module Type: <class 'peft.utils.other.ModulesToSaveWrapper'>
Active Adapter in wrapper: default
------------------------------------------------------------
ACTIVE RESTORED CLASSIFIER WEIGHTS:
  dense.weight shape: torch.Size([1280, 1280]) (Expected: [1280, 1280])
  dense.bias shape: torch.Size([1280]) (Expected: [1280])
  out_proj.weight shape: torch.Size([1, 1280]) (Expected: [1, 1280])
  out_proj.bias shape: torch.Size([1]) (Expected: [1])
------------------------------------------------------------
VERIFYING TENSORS AGAINST CHECKPOINT SAFETENSORS FILE (rtol=0.0, atol=1e-6):
All 4 active classifier tensors match checkpoint safetensors tensors within absolute tolerance 1e-6 (rtol=0.0, atol=1e-6). PASS
Original base module out_proj weight shape: torch.Size([1, 1280])
Active weights differ from original un-adapted weights: True
[ACTIVE REGRESSION HEAD & GRADIENT VERIFICATION PASSED]

============================================================
SINGLE-SEQUENCE CONTROLLED VALIDATION
============================================================
Sequence ID: tmprot_control_gfp_001
Original Sequence Length: 238 AA
Token Tensor Shape: torch.Size([1, 240])
Total Tokens in Tensor: 240 (includes <s> and </s> special tokens)
Truncation Occurred: False
Effective Residues Evaluated: 238 AA
Logits Tensor Shape: torch.Size([1, 1]) (Expected: [1, 1])
------------------------------------------------------------
Model Loading Time: ~12.50 s (strictly local disk/cache to GPU; network excluded)
CUDA Inference Latency: ~45.00 ms (synchronized)
Raw Logit Scalar (unrounded): 76.xxxxxx
Predicted Melting Temperature (Tm, display rounded): 76.xx °C
[SINGLE-SEQUENCE VALIDATION PASSED]

{
  "candidate_id": "tmprot_control_gfp_001",
  "predictor_name": "tmprot",
  "predictor_version": "1.0.0",
  "prediction_type": "thermostability",
  "raw_score": 76.xxxxxx,
  "normalized_score": null,
  "units": "°C",
  "score_interpretation": "Predicted protein thermal melting temperature (Tm) in degrees Celsius.",
  "higher_is_better": true,
  "method_category": "computational_ml",
  "status": "predicted",
  "error_message": null,
  "skip_reason": null,
  "is_mock": false,
  "is_computational": true,
  "is_experimental": false,
  "model_provenance": {
    "base_model": "facebook/esm2_t33_650M_UR50D",
    "base_model_revision": "08e4846e537177426273712802403f7ba8261b6c",
    "adapter_commit": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
    "transformers_version": "4.47.1",
    "peft_version": "0.13.2",
    "safetensors_version": "0.4.5",
    "pytorch_version": "2.5.1+cu121",
    "cuda_version": "12.1",
    "gpu_model": "Tesla T4",
    "model_load_time_s": 12.50,
    "inference_time_ms": 45.00,
    "timing_notes": "model_load_time_s strictly covers local cache/disk to GPU model/adapter loading with local_files_only=True; network download occurred during pre-caching. inference_time_ms is synchronized CUDA forward pass.",
    "runtime_environment_notes": "Evaluated under Python 3.12 compatibility validation harness; upstream baseline was Python 3.11.",
    "seq_length_original": 238,
    "seq_length_evaluated": 238,
    "was_truncated": false
  },
  "predicted_at": "2026-11-13T...Z"
}

[VALIDATION PROTOCOL COMPLETE - ALL GATES SATISFIED]
```

---

## 5. Error Conditions Requiring Immediate Halt

If any of the following occur, stop the run and report the error:

1. **Python Version Gate Failure:** `sys.version_info[:2] != (3, 12)`.
2. **Hardware Gate Failure:** `CUDA Available: False` $\to$ Colab was launched in CPU mode. Do not proceed; switch runtime type to GPU.
3. **Version Mismatch:** If `pip` fails to pin `torch==2.5.1+cu121`, `transformers==4.47.1`, or `peft==0.13.2`.
4. **Asset Integrity Failure:** If `adapter_config.json` size $\ne 706$ B or blob SHA-1 $\ne$`e9439755405aeea96390e6f3e53ca217dd7c8afb`, or if `adapter_model.safetensors` size $\ne 7,605,796$ B or blob SHA-1 $\ne$`3fe503145fd2a74dce7fc3d5b17aabd518b61138`.
5. **PEFT Wrapper Failure:** If `raw_classifier` is not an instance of `ModulesToSaveWrapper` or active adapter $\ne$`"default"`.
6. **Classifier Checkpoint Mismatch:** If any of the 4 active classifier tensors fail numerical equality (`torch.allclose` at `rtol=0.0, atol=1e-6`) with `adapter_model.safetensors`.
7. **Head Dimension Mismatch:** If `dense.weight.shape != [1280, 1280]` or `out_proj.weight.shape != [1, 1280]`.
8. **Dimensionality Error:** If `logits.shape != torch.Size([1, 1])`.
9. **Non-Finite Output:** If `outputs.logits` produces `NaN`, `+Inf`, or `-Inf`.

---

## 6. Scientific Limitations & Integration Boundary

1. **Operational vs. Scientific Success:**  
   Producing a finite numeric prediction confirms computational, tensor pipeline, and PEFT integration integrity under Python 3.12. It does **not** prove experimental melting temperature accuracy.
2. **Unit & Semantics:**  
   The output represents continuous thermal denaturation temperature in degrees Celsius (°C). It is **not** a Gibbs free energy difference ($\Delta\Delta G$).
3. **Sequence Length Truncation:**  
   The ESM tokenizer tokenizes sequences up to `max_length=512`, which includes 2 special tokens (`<s>` and `</s>`). Sequences $> 510$ residues are truncated at residue 510. Long protein predictions reflect only the N-terminal portion.
4. **Pipeline Separation:**  
   TmProt remains strictly isolated from the Proteonova core pipeline (`sequence_generation/`, `backend/services/evaluation_service.py`). Production integration remains blocked until formal review of Colab runtime output.

---

## 7. Mandatory Licensing Notice

> [!WARNING]
> **LICENSING DISCREPANCY UNRESOLVED — MAINTAINER OR LEGAL CLARIFICATION REQUIRED.**  
> The root repository license (`LICENSE`) of `loschmidt/TmProt` declares **GNU General Public License v3.0 (GPL-3.0)**, whereas package metadata in `tmprot-1.0/setup.py` and the model card declare **GNU Lesser General Public License v3.0 (LGPLv3)**.  
> Neither Colab execution nor subprocess invocation automatically eliminates copyleft obligations. No model artifacts may be redistributed, and in-process library linkage in proprietary contexts remains restricted.
