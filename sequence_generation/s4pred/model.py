"""PyTorch neural network architecture for S4PRED single-sequence secondary structure prediction.

Based on the official UCL Bioinformatics Group architecture:
Moffat & Jones (2021), Bioinformatics, 37(21):3744-3751.
DOI: 10.1093/bioinformatics/btab491
Official Repository: https://github.com/psipred/s4pred
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import List, Tuple, Optional


# Canonical 20 amino acid encoding dictionary matching official utilities.py
AA_TO_INT = {
    'A': 0, 'R': 1, 'N': 2, 'D': 3, 'C': 4,
    'Q': 5, 'E': 6, 'G': 7, 'H': 8, 'I': 9,
    'L': 10, 'K': 11, 'M': 12, 'F': 13, 'P': 14,
    'S': 15, 'T': 16, 'W': 17, 'Y': 18, 'V': 19,
}
# Non-canonical / unknown amino acids mapped to index 20, padding index is 21
UNKNOWN_AA_IDX = 20
PADDING_IDX = 21

INT_TO_CHAR = {0: "C", 1: "H", 2: "E"}


def sequence_to_indices(sequence: str, strict: bool = True) -> List[int]:
    """
    Converts an amino acid sequence string to integer token indices for S4PRED.
    
    Args:
        sequence: Amino acid string.
        strict: If True, raises ValueError on non-canonical characters (e.g. X, B, Z, J, U).
                If False, maps non-canonical characters to index 20 (unknown).
    """
    cleaned = sequence.strip().upper()
    indices = []
    for pos, aa in enumerate(cleaned):
        if aa in AA_TO_INT:
            indices.append(AA_TO_INT[aa])
        elif not strict:
            indices.append(UNKNOWN_AA_IDX)
        else:
            raise ValueError(
                f"Invalid non-canonical amino acid character '{aa}' at 0-indexed position {pos}. "
                f"S4PRED strict validation requires canonical 20-letter IUPAC symbols."
            )
    return indices


class ResidueEmbedding(nn.Embedding):
    """Residue embedding layer with vocabulary size 22 and padding index 21."""
    def __init__(self, vocab_size: int = 22, embed_size: int = 128, padding_idx: int = PADDING_IDX):
        super().__init__(vocab_size, embed_size, padding_idx=padding_idx)


class GRUnet(nn.Module):
    """
    Single AWD-GRU component model for S4PRED inference.
    
    Contains:
    - ResidueEmbedding(22 -> 128)
    - 3-layer bidirectional GRU(128 -> 1024, bidirectional=True)
    - Linear projection layer(2048 -> 3)
    - Log-Softmax activation over the 3 classes (C=0, H=1, E=2)
    """
    def __init__(
        self,
        lstm_hdim: int = 1024,
        embed_size: int = 128,
        num_layers: int = 3,
        bidirectional: bool = True,
        outsize: int = 3,
    ):
        super().__init__()
        self.lstm_hdim = lstm_hdim
        self.embed = ResidueEmbedding(vocab_size=22, embed_size=embed_size, padding_idx=PADDING_IDX)
        self.lstm = nn.GRU(
            embed_size,
            lstm_hdim,
            num_layers=num_layers,
            bidirectional=bidirectional,
            batch_first=True,
            dropout=0.0
        )
        self.outlayer = nn.Linear(lstm_hdim * 2 if bidirectional else lstm_hdim, outsize)
        self.finalact = F.log_softmax

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Forward pass.
        
        Args:
            x: Tensor of shape [batch_size, seq_len] with integer residue tokens.
            
        Returns:
            Log-probabilities tensor of shape [batch_size, seq_len, 3].
        """
        emb = self.embed(x)
        out, _ = self.lstm(emb)
        logits = self.outlayer(out)
        log_probs = self.finalact(logits, dim=-1)
        return log_probs


class S4PREDEnsemble(nn.Module):
    """
    Ensemble of five independent AWD-GRU component models combining predictions
    via normalized geometric aggregation (logarithmic pooling with uniform weights of 0.2).
    """
    def __init__(self):
        super().__init__()
        self.model_1 = GRUnet()
        self.model_2 = GRUnet()
        self.model_3 = GRUnet()
        self.model_4 = GRUnet()
        self.model_5 = GRUnet()

    @property
    def models(self) -> List[GRUnet]:
        return [self.model_1, self.model_2, self.model_3, self.model_4, self.model_5]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Ensemble forward pass.
        
        Computes the weighted sum of log-softmax outputs across the 5 models:
            log P_comb = sum_{m=1..5} 0.2 * log P_m
        
        Args:
            x: Integer token tensor of shape [batch_size, seq_len]
            
        Returns:
            Combined log-probabilities of shape [batch_size, seq_len, 3]
        """
        y1 = self.model_1(x)
        y2 = self.model_2(x)
        y3 = self.model_3(x)
        y4 = self.model_4(x)
        y5 = self.model_5(x)
        return y1 * 0.2 + y2 * 0.2 + y3 * 0.2 + y4 * 0.2 + y5 * 0.2
