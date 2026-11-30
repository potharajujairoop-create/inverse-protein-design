"""Deterministic mock HTTP wire harness simulating a remote prediction microservice.

Designed for automated unit and integration tests. Adheres strictly to the IPDP-2
scientific safety rules:
1. Every synthetic structure and confidence value is explicitly marked as mock.
2. Embedded REMARK 999 headers explicitly label structures as synthetic fixtures.
3. Under no circumstances can this harness generate unmarked structures capable of
   evading downstream mock quarantine in production comparison.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional
import uuid

import httpx

# Canonical 1-letter to 3-letter mapping
AA1_TO_AA3 = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def generate_synthetic_pdb(
    sequence: str,
    candidate_id: str = "mock_cand",
    mean_plddt: float = 85.0,
) -> str:
    """
    Generates deterministic synthetic PDB coordinates with mandatory REMARK 999 headers.
    """
    lines = [
        "HEADER    SYNTHETIC STRUCTURE FIXTURE                     01-JAN-26   MOCK\n",
        f"TITLE     SYNTHETIC PREDICTION FOR {candidate_id}\n",
        "REMARK 999 SYNTHETIC TEST FIXTURE\n",
        "REMARK 999 NOT FOR BIOLOGICAL USE OR CANDIDATE RANKING\n",
    ]

    r_helix = 2.3
    c_pitch = 1.5
    theta_step = 100.0 * (math.pi / 180.0)

    atom_idx = 1
    for res_idx, aa in enumerate(sequence, start=1):
        res_name = AA1_TO_AA3.get(aa, "ALA")
        theta = (res_idx - 1) * theta_step
        z = (res_idx - 1) * c_pitch
        plddt_val = min(100.0, max(0.0, mean_plddt + (res_idx % 5) - 2.0))

        # N atom
        x_n = (r_helix - 0.5) * math.cos(theta - 0.2)
        y_n = (r_helix - 0.5) * math.sin(theta - 0.2)
        z_n = z - 0.5
        lines.append(
            f"ATOM  {atom_idx:5d}  N   {res_name:3s} A{res_idx:4d}    "
            f"{x_n:8.3f}{y_n:8.3f}{z_n:8.3f}  1.00{plddt_val:6.2f}           N\n"
        )
        atom_idx += 1

        # CA atom
        x_ca = r_helix * math.cos(theta)
        y_ca = r_helix * math.sin(theta)
        z_ca = z
        lines.append(
            f"ATOM  {atom_idx:5d}  CA  {res_name:3s} A{res_idx:4d}    "
            f"{x_ca:8.3f}{y_ca:8.3f}{z_ca:8.3f}  1.00{plddt_val:6.2f}           C\n"
        )
        atom_idx += 1

        # C atom
        x_c = (r_helix + 0.5) * math.cos(theta + 0.2)
        y_c = (r_helix + 0.5) * math.sin(theta + 0.2)
        z_c = z + 0.5
        lines.append(
            f"ATOM  {atom_idx:5d}  C   {res_name:3s} A{res_idx:4d}    "
            f"{x_c:8.3f}{y_c:8.3f}{z_c:8.3f}  1.00{plddt_val:6.2f}           C\n"
        )
        atom_idx += 1

        # O atom
        x_o = (r_helix + 1.2) * math.cos(theta + 0.3)
        y_o = (r_helix + 1.2) * math.sin(theta + 0.3)
        z_o = z + 0.6
        lines.append(
            f"ATOM  {atom_idx:5d}  O   {res_name:3s} A{res_idx:4d}    "
            f"{x_o:8.3f}{y_o:8.3f}{z_o:8.3f}  1.00{plddt_val:6.2f}           O\n"
        )
        atom_idx += 1

    lines.append("TER\nEND\n")
    return "".join(lines)


def generate_synthetic_mmcif(
    sequence: str,
    candidate_id: str = "mock_cand",
    mean_plddt: float = 85.0,
) -> str:
    """
    Generates deterministic synthetic mmCIF coordinates with mandatory synthetic labels.
    """
    lines = [
        "data_MOCK\n",
        "#\n",
        f"_entry.id   MOCK_{candidate_id}\n",
        "#\n",
        "_struct.title 'SYNTHETIC TEST FIXTURE REMARK 999'\n",
        "#\n",
        "loop_\n",
        "_atom_site.group_PDB\n",
        "_atom_site.id\n",
        "_atom_site.type_symbol\n",
        "_atom_site.label_atom_id\n",
        "_atom_site.label_alt_id\n",
        "_atom_site.label_comp_id\n",
        "_atom_site.label_asym_id\n",
        "_atom_site.label_entity_id\n",
        "_atom_site.label_seq_id\n",
        "_atom_site.pdbx_PDB_ins_code\n",
        "_atom_site.Cartn_x\n",
        "_atom_site.Cartn_y\n",
        "_atom_site.Cartn_z\n",
        "_atom_site.occupancy\n",
        "_atom_site.B_iso_or_equiv\n",
        "_atom_site.auth_seq_id\n",
        "_atom_site.auth_comp_id\n",
        "_atom_site.auth_asym_id\n",
        "_atom_site.auth_atom_id\n",
        "_atom_site.pdbx_PDB_model_num\n",
    ]

    r_helix = 2.3
    c_pitch = 1.5
    theta_step = 100.0 * (math.pi / 180.0)

    atom_idx = 1
    for res_idx, aa in enumerate(sequence, start=1):
        res_name = AA1_TO_AA3.get(aa, "ALA")
        theta = (res_idx - 1) * theta_step
        z = (res_idx - 1) * c_pitch
        plddt_val = min(100.0, max(0.0, mean_plddt + (res_idx % 5) - 2.0))

        # CA atom
        x_ca = r_helix * math.cos(theta)
        y_ca = r_helix * math.sin(theta)
        z_ca = z
        lines.append(
            f"ATOM {atom_idx} C CA . {res_name} A 1 {res_idx} ? "
            f"{x_ca:.3f} {y_ca:.3f} {z_ca:.3f} 1.00 {plddt_val:.2f} {res_idx} {res_name} A CA 1\n"
        )
        atom_idx += 1

    lines.append("#\n")
    return "".join(lines)


class MockRemotePredictionTransport(httpx.BaseTransport):
    """
    Deterministic in-memory httpx transport simulating a remote structure prediction service.

    Supports comprehensive test modes for:
    - Successful PDB/mmCIF predictions
    - Direct confidence and PAE matrix metadata
    - HTTP status error codes (400, 401, 403, 404, 429, 500, 502, 503)
    - Connection timeouts and Read timeouts
    - Malformed JSON responses and invalid API versions
    - Identity mismatches (candidate ID, sequence SHA-256)
    - Corrupted structure payloads and dimension-mismatched PAE
    - Asynchronous polling lifecycles (pending -> completed)
    - Chunked and oversized payload protection
    - Custom provenance declarations and invalid PAE numerical values (NaN, Inf, negative)
    """

    def __init__(
        self,
        mode: str = "success_pdb",
        fail_attempts: int = 0,
        async_poll_steps: int = 2,
        custom_provenance: Optional[str] = None,
        custom_pae_matrix: Optional[Any] = None,
        custom_pae_indexing: Optional[str] = None,
        is_mock_response: bool = True,
    ):
        """
        Args:
            mode: Simulation scenario identifier.
            fail_attempts: Number of initial failures before succeeding (tests retries).
            async_poll_steps: Number of 'running' responses before 'completed'.
            custom_provenance: Optional custom confidence_provenance string to return.
            custom_pae_matrix: Optional custom PAE matrix object to return.
            custom_pae_indexing: Optional custom pae_indexing_convention to return.
            is_mock_response: Whether response contains is_mock=True.
        """
        self.mode = mode
        self.fail_attempts = fail_attempts
        self.async_poll_steps = async_poll_steps
        self.custom_provenance = custom_provenance
        self.custom_pae_matrix = custom_pae_matrix
        self.custom_pae_indexing = custom_pae_indexing
        self.is_mock_response = is_mock_response
        self.attempts_made = 0
        self.poll_count = 0
        self.recorded_requests: List[httpx.Request] = []
        self.last_candidate_id: Optional[str] = None
        self.last_sequence: Optional[str] = None
        self.last_sequence_sha256: Optional[str] = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.recorded_requests.append(request)
        self.attempts_made += 1

        if request.content:
            try:
                data = json.loads(request.content.decode("utf-8"))
                if "candidate_id" in data:
                    self.last_candidate_id = data["candidate_id"]
                if "input_sequence" in data:
                    self.last_sequence = data["input_sequence"]
                if "sequence_sha256" in data:
                    self.last_sequence_sha256 = data["sequence_sha256"]
            except Exception:
                pass

        # 1. Transient failure simulation (tests retries)
        if self.attempts_made <= self.fail_attempts:
            return httpx.Response(503, headers={"Content-Type": "application/json"}, json={"error": "Service Unavailable"})

        # 2. Timeouts
        if self.mode == "connection_timeout":
            raise httpx.ConnectTimeout("Mock connection timeout")
        if self.mode == "read_timeout":
            raise httpx.ReadTimeout("Mock read timeout")
        if self.mode == "connection_error":
            raise httpx.ConnectError("Mock connection refused")

        # 3. HTTP status errors
        if self.mode == "http_400":
            return httpx.Response(400, headers={"Content-Type": "application/json"}, json={"error": "Bad request", "message": "Invalid amino acid"})
        if self.mode == "http_401":
            return httpx.Response(401, headers={"Content-Type": "application/json"}, json={"error": "Unauthorized", "message": "Invalid API key"})
        if self.mode == "http_403":
            return httpx.Response(403, headers={"Content-Type": "application/json"}, json={"error": "Forbidden", "message": "Access denied"})
        if self.mode == "http_404":
            return httpx.Response(404, headers={"Content-Type": "application/json"}, json={"error": "Not Found", "message": "Resource not found"})
        if self.mode == "http_429":
            return httpx.Response(429, headers={"Content-Type": "application/json", "Retry-After": "1"}, json={"error": "Too Many Requests"})
        if self.mode == "http_500":
            return httpx.Response(500, headers={"Content-Type": "application/json"}, json={"error": "Internal Server Error"})
        if self.mode == "http_503":
            return httpx.Response(503, headers={"Content-Type": "application/json"}, json={"error": "Service Unavailable"})

        # 4. Chunked & Oversized Body Simulation
        if self.mode == "content_length_oversized":
            return httpx.Response(
                200,
                headers={"Content-Type": "application/json", "Content-Length": "100000000"},
                content=b'{"api_version": "1.0"}',
            )
        if self.mode == "chunked_oversized":
            # Omits Content-Length header using streaming generator, provides oversized byte payload (500 KB)
            def _oversized_stream():
                for _ in range(50):
                    yield b"X" * 10000

            return httpx.Response(
                200,
                headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
                content=_oversized_stream(),
            )
        if self.mode == "chunked_valid":
            # Valid JSON body, but headers explicitly omit Content-Length via generator
            body = self._build_success_body(request, structure_format="pdb")
            content_bytes = json.dumps(body, allow_nan=True).encode("utf-8")

            def _valid_stream():
                chunk_sz = 1024
                for i in range(0, len(content_bytes), chunk_sz):
                    yield content_bytes[i:i + chunk_sz]

            return httpx.Response(
                200,
                headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
                content=_valid_stream(),
            )

        # 5. Malformed Content / Contract Violations
        if self.mode == "malformed_json":
            return httpx.Response(200, headers={"Content-Type": "application/json"}, text="{malformed_json: true,")
        if self.mode == "invalid_api_version":
            body = self._build_success_body(request, api_version="99.0")
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)
        if self.mode == "candidate_mismatch":
            body = self._build_success_body(request, candidate_id="wrong_candidate_id")
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)
        if self.mode == "hash_mismatch":
            body = self._build_success_body(request, sequence_sha256="0" * 64)
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)
        if self.mode == "missing_structure":
            body = self._build_success_body(request)
            body["structure_content"] = ""
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)
        if self.mode == "corrupt_structure":
            body = self._build_success_body(request)
            body["structure_content"] = "THIS IS NOT A VALID PDB FILE\nCORRUPTED_TEXT"
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)
        if self.mode == "invalid_pae_dimensions":
            body = self._build_success_body(request)
            body["confidence_metadata"]["pae_matrix"] = [[1.0, 2.0], [3.0, 4.0]]  # 2x2 instead of LxL
            return httpx.Response(200, headers={"Content-Type": "application/json"}, json=body)

        # 6. Async Polling simulation
        if self.mode == "async_polling":
            if request.method == "POST":
                return httpx.Response(
                    202,
                    headers={"Content-Type": "application/json"},
                    json={
                        "api_version": "1.0",
                        "status": "pending",
                        "prediction_id": "pred-async-1234",
                        "candidate_id": self.last_candidate_id or "mock_cand",
                    },
                )
            elif request.method == "GET":
                self.poll_count += 1
                if self.poll_count < self.async_poll_steps:
                    return httpx.Response(
                        200,
                        headers={"Content-Type": "application/json"},
                        json={
                            "api_version": "1.0",
                            "status": "running",
                            "prediction_id": "pred-async-1234",
                            "candidate_id": self.last_candidate_id or "mock_cand",
                        },
                    )
                # Final completed response
                body = self._build_success_body(request, prediction_id="pred-async-1234")
                content_bytes = json.dumps(body, allow_nan=True).encode("utf-8")
                return httpx.Response(200, headers={"Content-Type": "application/json"}, content=content_bytes)

        # 7. Standard successful predictions (PDB or mmCIF)
        if self.mode == "success_mmcif":
            body = self._build_success_body(request, structure_format="mmcif")
            content_bytes = json.dumps(body, allow_nan=True).encode("utf-8")
            return httpx.Response(200, headers={"Content-Type": "application/json"}, content=content_bytes)

        # Default: success_pdb
        body = self._build_success_body(request, structure_format="pdb")
        content_bytes = json.dumps(body, allow_nan=True).encode("utf-8")
        return httpx.Response(200, headers={"Content-Type": "application/json"}, content=content_bytes)

    def _build_success_body(
        self,
        request: httpx.Request,
        api_version: str = "1.0",
        candidate_id: Optional[str] = None,
        sequence_sha256: Optional[str] = None,
        structure_format: str = "pdb",
        prediction_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Constructs a valid mock service response payload from request."""
        req_data: Dict[str, Any] = {}
        if request.content:
            try:
                req_data = json.loads(request.content.decode("utf-8"))
            except Exception:
                pass

        seq = req_data.get("input_sequence") or self.last_sequence or "MQIFVKTLTGKTITLE"
        cand = candidate_id or req_data.get("candidate_id") or self.last_candidate_id or "cand_001"
        computed_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
        sha = sequence_sha256 or req_data.get("sequence_sha256") or self.last_sequence_sha256 or computed_sha
        pred_id = prediction_id or f"pred-{uuid.uuid4().hex[:10]}"

        # Generate synthetic coordinates with mandatory mock header
        if structure_format == "mmcif":
            structure_str = generate_synthetic_mmcif(seq, candidate_id=cand, mean_plddt=88.5)
        else:
            structure_str = generate_synthetic_pdb(seq, candidate_id=cand, mean_plddt=88.5)

        # Generate confidence metadata (pLDDT & PAE)
        l_seq = len(seq)
        plddt_vals = [min(100.0, max(50.0, 85.0 + (i % 7) - 3.0)) for i in range(l_seq)]
        mean_plddt = sum(plddt_vals) / l_seq

        # PAE: LxL matrix with low error on diagonal, higher off-diagonal
        if self.custom_pae_matrix is not None:
            pae_mat = self.custom_pae_matrix
        else:
            pae_mat = [
                [float(min(31.75, abs(i - j) * 0.8)) for j in range(l_seq)]
                for i in range(l_seq)
            ]

        provenance = self.custom_provenance or "adapter_verified"
        indexing_convention = self.custom_pae_indexing or "candidate_sequence"

        return {
            "api_version": api_version,
            "prediction_id": pred_id,
            "request_id": req_data.get("request_id", f"req-{uuid.uuid4().hex[:8]}"),
            "candidate_id": cand,
            "sequence_sha256": sha,
            "predictor_name": req_data.get("predictor_name", "remote_esmfold"),
            "predictor_version": "1.0.0",
            "checkpoint_version": "esmfold_3B_v1",
            "status": "completed",
            "structure_format": structure_format,
            "structure_content": structure_str,
            "confidence_metadata": {
                "plddt_values": plddt_vals,
                "mean_plddt": mean_plddt,
                "plddt_source": "direct_output",
                "confidence_provenance": provenance,
                "pae_matrix": pae_mat,
                "pae_indexing_convention": indexing_convention,
                "confidence_method": "mock_synthetic_confidence",
                "warnings": ["Synthetic test fixture confidence"],
            },
            "is_mock": self.is_mock_response,
            "errors": [],
            "warnings": ["Synthetic test fixture"],
        }
