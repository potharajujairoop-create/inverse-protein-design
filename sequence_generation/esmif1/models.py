"""Data structures and internal representations for the ESM-IF1 adapter."""

from typing import List, Dict, Any, Optional, Sequence, Iterator, Tuple
from pydantic import BaseModel, Field

# Standard 20 canonical amino acids for biological candidate sequence validation
CANONICAL_AMINO_ACIDS = tuple("ACDEFGHIKLMNPQRSTVWY")
ESMIF1_CANONICAL_AAS = CANONICAL_AMINO_ACIDS  # Backwards compatibility alias


class MockESMAlphabet:
    """
    Test double reproducing the essential official Alphabet interface
    for offline unit testing without requiring fair-esm to be installed.
    """

    def __init__(self, tokens: Optional[Sequence[str]] = None):
        self.tokens = list(tokens) if tokens is not None else [
            "<pad>", "<unk>", "L", "A", "G", "V", "S", "E", "R", "T",
            "I", "D", "P", "K", "Q", "N", "F", "Y", "M", "H",
            "W", "C", "X", "B", "U", "Z", "O", ".", "-", "<",
            "null_1", "mask", "<eos>"
        ]
        self.tok_to_idx = {tok: idx for idx, tok in enumerate(self.tokens)}
        self.padding_idx = self.tok_to_idx.get("<pad>", 0)
        self.cls_idx = self.tok_to_idx.get("<cath>", 0)
        self.eos_idx = self.tok_to_idx.get("<eos>", len(self.tokens) - 1)
        self.unk_idx = self.tok_to_idx.get("<unk>", 1)

    def get_idx(self, tok: str) -> int:
        return self.tok_to_idx.get(tok, self.unk_idx)

    def get_tok(self, idx: int) -> str:
        return self.tokens[idx] if 0 <= idx < len(self.tokens) else "<unk>"

    def __len__(self) -> int:
        return len(self.tokens)


# Legacy reference alias for offline test double tokens
ESMIF1_ALPHABET = tuple(MockESMAlphabet().tokens)
AA_TO_INDEX: Dict[str, int] = {token: idx for idx, token in enumerate(ESMIF1_ALPHABET)}
INDEX_TO_AA: Dict[int, str] = {idx: token for idx, token in enumerate(ESMIF1_ALPHABET)}


class ESMIF1ModelBundle:
    """
    Container holding an instantiated ESM-IF1 model and its official alphabet.
    Supports attribute access (bundle.model, bundle.alphabet) and tuple unpacking:
    model, alphabet = bundle.
    """

    def __init__(self, model: Any, alphabet: Any, is_mock: bool = False):
        self.model = model
        self.alphabet = alphabet
        self.is_mock = is_mock

    def eval(self) -> "ESMIF1ModelBundle":
        if hasattr(self.model, "eval") and callable(self.model.eval):
            self.model.eval()
        return self

    def to(self, device: Any) -> "ESMIF1ModelBundle":
        if hasattr(self.model, "to") and callable(self.model.to):
            self.model.to(device)
        return self

    def __iter__(self) -> Iterator[Any]:
        yield self.model
        yield self.alphabet

    def __getitem__(self, idx: int) -> Any:
        return (self.model, self.alphabet)[idx]

    def __repr__(self) -> str:
        return f"ESMIF1ModelBundle(model={type(self.model).__name__}, alphabet={type(self.alphabet).__name__}, is_mock={self.is_mock})"


class ESMIF1InputTensors(BaseModel):
    """
    Structured representation of 3D backbone inputs for ESM-IF1.
    Contains coordinates for N, CA, C atoms per residue [L, 3, 3].
    """
    structure_id: str = Field(..., description="Target structure identifier")
    chain_id: str = Field(..., description="Target chain identifier")
    sequence: str = Field(..., description="Native amino acid sequence")
    sequence_length: int = Field(..., description="Total residue count")
    
    # 3D Cartesian coordinates for [L, 3, 3] (N, CA, C) in Ångströms
    # Represented as List[List[List[float]]] for serialization, with float('inf') for masked residues
    coords: List[List[List[float]]] = Field(
        ...,
        description="Backbone coordinates for [N, CA, C] across all residues"
    )
    
    # Boolean mask: True for residues where all N, CA, C coordinates are finite
    coord_mask: List[bool] = Field(
        ...,
        description="Boolean validity mask per residue (True if complete and finite)"
    )
    
    # Indices of residues that were intentionally masked with infinity
    masked_positions: List[int] = Field(
        default_factory=list,
        description="0-indexed sequence positions where coordinates were masked to infinity"
    )
    
    # Source residue mapping context from Phase 2
    residue_mappings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Phase 2 PDB residue mapping metadata"
    )


class ESMIF1InferenceResult(BaseModel):
    """Raw inference and scoring output payload from ESM-IF1."""
    sequences: List[str] = Field(..., description="Generated candidate amino acid sequences")
    scores: List[float] = Field(
        ...,
        description="Primary native model scores (conditional log-likelihood per candidate)"
    )
    log_likelihoods_fullseq: List[float] = Field(
        default_factory=list,
        description="Conditional log-likelihood averaged across all sequence positions"
    )
    log_likelihoods_withcoord: List[float] = Field(
        default_factory=list,
        description="Conditional log-likelihood averaged only over positions with finite coordinates"
    )
    perplexities: List[float] = Field(
        default_factory=list,
        description="Derived perplexities exp(-LL)"
    )
    is_mock: bool = Field(False, description="True if output was produced by test double")
    generation_parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Execution hyperparameters (temperature, seed, device, etc.)"
    )
