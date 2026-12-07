"""Bernoulli visible-unit RBM for implicit-feedback book recommendation.

Each visible unit represents a book in one tenant's pseudonymized catalog. A user is
represented by a sparse positive-interaction history. The model learns co-consumption
structure with CD-k; it does not need globally comparable user IDs at serving time.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import torch
from torch import nn
from torch.nn import functional as F


class BernoulliRBM(nn.Module):
    """Bernoulli-Bernoulli RBM trained with contrastive divergence.

    Parameters
    ----------
    n_items:
        Number of tenant-local catalog works represented by visible units.
    n_hidden:
        Latent factors. Memory is approximately ``n_items * n_hidden * 4`` bytes
        in float32, plus biases. Keep the catalog vocabulary capped per release.
    """

    def __init__(self, n_items: int, n_hidden: int = 128, weight_std: float = 0.01):
        super().__init__()
        if n_items < 2:
            raise ValueError("BernoulliRBM requires at least two visible items")
        if n_hidden < 4:
            raise ValueError("n_hidden must be at least 4")
        self.n_items = int(n_items)
        self.n_hidden = int(n_hidden)
        self.weight = nn.Parameter(torch.empty(self.n_items, self.n_hidden))
        self.visible_bias = nn.Parameter(torch.zeros(self.n_items))
        self.hidden_bias = nn.Parameter(torch.zeros(self.n_hidden))
        nn.init.normal_(self.weight, mean=0.0, std=weight_std)

    def hidden_prob(self, visible: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(F.linear(visible, self.weight.t(), self.hidden_bias))

    def visible_prob(self, hidden: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(F.linear(hidden, self.weight, self.visible_bias))

    def sample_bernoulli(self, probabilities: torch.Tensor) -> torch.Tensor:
        return torch.bernoulli(probabilities)

    def free_energy(self, visible: torch.Tensor) -> torch.Tensor:
        hidden_logits = F.linear(visible, self.weight.t(), self.hidden_bias)
        return -(visible * self.visible_bias).sum(dim=-1) - F.softplus(hidden_logits).sum(dim=-1)

    def contrastive_divergence(self, visible_0: torch.Tensor, k: int = 1) -> tuple[torch.Tensor, torch.Tensor]:
        """Return CD-k loss and detached reconstruction probabilities."""
        if visible_0.ndim != 2 or visible_0.shape[1] != self.n_items:
            raise ValueError(f"visible_0 must have shape [batch, {self.n_items}]")
        if k < 1:
            raise ValueError("CD-k requires k >= 1")
        visible_0 = visible_0.float()
        with torch.no_grad():
            visible_k = visible_0
            for _ in range(k):
                hidden_k = self.sample_bernoulli(self.hidden_prob(visible_k))
                visible_k = self.sample_bernoulli(self.visible_prob(hidden_k))
        loss = (self.free_energy(visible_0) - self.free_energy(visible_k.detach())).mean()
        return loss, self.visible_prob(self.hidden_prob(visible_0)).detach()

    @torch.inference_mode()
    def reconstruct_probabilities(self, visible: torch.Tensor) -> torch.Tensor:
        """P(v_j=1 | history) for every item; supports CPU and CUDA."""
        self.eval()
        return self.visible_prob(self.hidden_prob(visible.float()))

    @torch.inference_mode()
    def score_history(self, item_indices: Sequence[int], candidate_indices: Sequence[int] | None = None,
                      device: torch.device | str | None = None) -> torch.Tensor:
        """Reconstruction probabilities for candidates from an item-index history."""
        target_device = torch.device(device) if device is not None else self.weight.device
        visible = torch.zeros((1, self.n_items), dtype=torch.float32, device=target_device)
        valid = [int(i) for i in item_indices if 0 <= int(i) < self.n_items]
        if valid:
            visible[0, torch.tensor(sorted(set(valid)), dtype=torch.long, device=target_device)] = 1.0
        scores = self.reconstruct_probabilities(visible)[0]
        if candidate_indices is None:
            return scores
        indices = torch.as_tensor(candidate_indices, dtype=torch.long, device=target_device)
        if indices.numel() and (int(indices.min()) < 0 or int(indices.max()) >= self.n_items):
            raise IndexError("candidate item index is outside this RBM's tenant catalog")
        return scores.index_select(0, indices)


class SparseUserHistoryDataset(torch.utils.data.Dataset):
    """Materializes one dense minibatch row at a time from sparse user-item indices."""

    def __init__(self, histories: Iterable[Iterable[int]], n_items: int):
        self.histories = [sorted(set(int(i) for i in row if 0 <= int(i) < n_items)) for row in histories]
        self.n_items = int(n_items)
        self.histories = [row for row in self.histories if len(row) >= 2]
        if not self.histories:
            raise ValueError("No user histories with at least two distinct positive items")

    def __len__(self) -> int:
        return len(self.histories)

    def __getitem__(self, index: int) -> torch.Tensor:
        row = torch.zeros(self.n_items, dtype=torch.float32)
        indices = self.histories[index]
        row[torch.tensor(indices, dtype=torch.long)] = 1.0
        return row


def binary_user_histories(rows, item_to_idx: dict[str, int], *, user_col: str = "user_id",
                          item_col: str = "work_id", minimum_items: int = 2) -> list[list[int]]:
    """Convert tenant-filtered, pseudonymized interactions to deduplicated visible sets."""
    grouped: dict[str, set[int]] = {}
    for row in rows.itertuples(index=False):
        user = str(getattr(row, user_col))
        item = item_to_idx.get(str(getattr(row, item_col)))
        if item is not None:
            grouped.setdefault(user, set()).add(int(item))
    return [sorted(values) for values in grouped.values() if len(values) >= minimum_items]
