"""Official ProteinNet neural network architecture for ProteinSolver.

Directly matches the official implementation in:
proteinsolver/models/proteinnet.py and notebooks/protein_train/191f05de/model.py
"""

import copy
from typing import Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.nn.modules.container import ModuleList

try:
    from torch_geometric.utils import scatter
except ImportError:
    def scatter(
        src: torch.Tensor,
        index: torch.Tensor,
        dim: int = 0,
        dim_size: Optional[int] = None,
        reduce: str = "add"
    ) -> torch.Tensor:
        """PyTorch-native fallback for scatter reduction if torch_geometric.utils.scatter is unavailable."""
        if dim_size is None:
            dim_size = int(index.max().item()) + 1 if index.numel() > 0 else 0
        shape = list(src.shape)
        shape[dim] = dim_size
        out = torch.zeros(shape, dtype=src.dtype, device=src.device)
        return out.scatter_reduce(
            dim,
            index.unsqueeze(-1).expand_as(src),
            src,
            reduce=reduce,
            include_self=False
        )


class EdgeConvMod(nn.Module):
    """
    EdgeConv module operating on graph nodes and normalized edge features.
    Matches official ProteinSolver EdgeConvMod specification.
    """

    def __init__(self, nn_module: nn.Module, aggr: str = "max"):
        super().__init__()
        self.nn = nn_module
        self.aggr = aggr

    def forward(
        self,
        x: torch.Tensor,
        edge_index: torch.Tensor,
        edge_attr: Optional[torch.Tensor] = None
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        row, col = edge_index
        x_in = x.unsqueeze(-1) if x.dim() == 1 else x

        if edge_attr is None:
            out = torch.cat([x_in[row], x_in[col]], dim=-1)
        else:
            out = torch.cat([x_in[row], x_in[col], edge_attr], dim=-1)

        out = self.nn(out)
        x_agg = scatter(out, row, dim=0, dim_size=x_in.size(0), reduce=self.aggr)
        return x_agg, out


class EdgeConvBatch(nn.Module):
    """
    Batch wrapper applying LayerNorm and Dropout to node and edge representations.
    Matches official ProteinSolver EdgeConvBatch specification.
    """

    def __init__(
        self,
        gnn: EdgeConvMod,
        hidden_size: int,
        batch_norm: bool = True,
        dropout: float = 0.2
    ):
        super().__init__()
        self.gnn = gnn

        x_post_modules = []
        edge_attr_post_modules = []

        if batch_norm:
            x_post_modules.append(nn.LayerNorm(hidden_size))
            edge_attr_post_modules.append(nn.LayerNorm(hidden_size))

        if dropout > 0:
            x_post_modules.append(nn.Dropout(dropout))
            edge_attr_post_modules.append(nn.Dropout(dropout))

        self.x_postprocess = nn.Sequential(*x_post_modules)
        self.edge_attr_postprocess = nn.Sequential(*edge_attr_post_modules)

    def forward(
        self,
        x: torch.Tensor,
        edge_index: torch.Tensor,
        edge_attr: Optional[torch.Tensor] = None
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        x_out, edge_attr_out = self.gnn(x, edge_index, edge_attr)
        x_out = self.x_postprocess(x_out)
        edge_attr_out = self.edge_attr_postprocess(edge_attr_out)
        return x_out, edge_attr_out


def get_graph_conv_layer(
    input_size: int,
    hidden_size: int,
    output_size: int,
    dropout: float = 0.2
) -> EdgeConvBatch:
    """Builds a single graph convolution layer composed of an MLP and EdgeConvBatch."""
    mlp = nn.Sequential(
        nn.Linear(input_size, hidden_size),
        nn.ReLU(),
        nn.Linear(hidden_size, output_size),
    )
    gnn = EdgeConvMod(nn_module=mlp, aggr="add")
    return EdgeConvBatch(gnn, output_size, batch_norm=True, dropout=dropout)


def _get_clones(module: nn.Module, n: int) -> ModuleList:
    """Creates n deep copies of a given module."""
    return ModuleList([copy.deepcopy(module) for _ in range(n)])


class ProteinNet(nn.Module):
    """
    Official 4-layer EdgeConv Graph Neural Network architecture for ProteinSolver.
    
    Architecture configuration (official checkpoint 191f05de):
        - embed_x: Embedding(21, 128) -> ReLU -> Linear(128, 128) -> LayerNorm(128)
        - embed_adj: Linear(2, 128) -> ReLU -> Linear(128, 128) -> LayerNorm(128)
        - graph_conv_0: EdgeConvBatch(mlp: 384 -> 256 -> 128, aggr='add')
        - graph_conv: 3x EdgeConvBatch(mlp: 384 -> 256 -> 128, aggr='add') with residual additions
        - linear_out: Linear(128, 20)
    """

    def __init__(
        self,
        x_input_size: int = 21,
        adj_input_size: int = 2,
        hidden_size: int = 128,
        output_size: int = 20,
        dropout: float = 0.2,
    ):
        super().__init__()
        self.x_input_size = x_input_size
        self.adj_input_size = adj_input_size
        self.hidden_size = hidden_size
        self.output_size = output_size

        self.embed_x = nn.Sequential(
            nn.Embedding(x_input_size, hidden_size),
            nn.ReLU(),
            nn.Linear(hidden_size, hidden_size),
            nn.LayerNorm(hidden_size),
        )

        self.embed_adj = nn.Sequential(
            nn.Linear(adj_input_size, hidden_size),
            nn.ReLU(),
            nn.Linear(hidden_size, hidden_size),
            nn.LayerNorm(hidden_size),
        ) if adj_input_size > 0 else None

        in_channels_0 = (2 + bool(adj_input_size)) * hidden_size
        self.graph_conv_0 = get_graph_conv_layer(
            input_size=in_channels_0,
            hidden_size=2 * hidden_size,
            output_size=hidden_size,
            dropout=dropout,
        )

        in_channels_n = 3 * hidden_size
        single_conv = get_graph_conv_layer(
            input_size=in_channels_n,
            hidden_size=2 * hidden_size,
            output_size=hidden_size,
            dropout=dropout,
        )
        self.graph_conv = _get_clones(single_conv, 3)

        self.linear_out = nn.Linear(hidden_size, output_size)

    def forward(
        self,
        x: torch.Tensor,
        edge_index: torch.Tensor,
        edge_attr: Optional[torch.Tensor] = None
    ) -> torch.Tensor:
        """
        Runs forward pass predicting residue logits [L, 20] from node indices and edges.
        
        Args:
            x: Node amino acid token indices [L], values in [0, 20] where 20 is MASK.
            edge_index: Graph edge indices [2, E].
            edge_attr: Normalized edge attributes [E, 2].
            
        Returns:
            Logits tensor [L, 20] over canonical 20 amino acids.
        """
        x_emb = self.embed_x(x)
        adj_emb = self.embed_adj(edge_attr) if (self.embed_adj is not None and edge_attr is not None) else None

        x_out, adj_out = self.graph_conv_0(x_emb, edge_index, adj_emb)
        x_curr = x_emb + x_out
        adj_curr = (adj_emb + adj_out) if adj_emb is not None else adj_out

        for i in range(3):
            x_curr = F.relu(x_curr)
            adj_curr = F.relu(adj_curr) if adj_curr is not None else None
            x_out, adj_out = self.graph_conv[i](x_curr, edge_index, adj_curr)
            x_curr = x_curr + x_out
            adj_curr = (adj_curr + adj_out) if adj_curr is not None else adj_out

        logits = self.linear_out(x_curr)
        return logits
