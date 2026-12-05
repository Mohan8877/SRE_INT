"""Frozen PyTorch Causal Sequence Transformer inference and parity verification for HDFS_v1."""

import argparse
import json
import math
from pathlib import Path

import torch
import torch.nn as nn
from drain3.drain import Drain

from ml.prepare import ROOT


class CausalLogTransformer(nn.Module):
    """Compact causal Transformer for next-template log sequence prediction."""

    def __init__(
        self,
        num_tokens: int,
        d_model: int = 128,
        nhead: int = 4,
        num_layers: int = 2,
        dim_ff: int = 256,
        dropout: float = 0.1,
        ctx_len: int = 64,
        stride: int = 32,
    ):
        super().__init__()
        self.ctx_len = ctx_len
        self.emb = nn.Embedding(num_tokens, d_model, padding_idx=num_tokens - 1)
        self.pos = nn.Embedding(ctx_len, d_model)
        layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=dim_ff,
            dropout=dropout,
            batch_first=True,
        )
        self.enc = nn.TransformerEncoder(layer, num_layers=num_layers)
        self.head = nn.Linear(d_model, num_tokens)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, t = x.shape
        pos_ids = torch.arange(t, device=x.device).unsqueeze(0).expand(b, t)
        h = self.emb(x) + self.pos(pos_ids)
        causal_mask = nn.Transformer.generate_square_subsequent_mask(t, device=x.device)
        pad_mask = x == self.emb.padding_idx
        h = self.enc(h, mask=causal_mask, src_key_padding_mask=pad_mask, is_causal=True)
        return self.head(h)


class FrozenHDFSDetector:
    """Loads a frozen Kaggle bundle + checkpoint and scores masked log sequences on CPU."""

    def __init__(self, bundle_path: Path, checkpoint_path: Path):
        self.bundle = json.loads(bundle_path.read_text())
        arch = self.bundle["arch"]
        vocab = self.bundle["vocab"]
        self.ctx_len = arch["ctx_len"]
        self.stride = arch["stride"]
        self.tok_unknown = vocab["unknown"]
        self.tok_start = vocab["start"]
        self.tok_end = vocab["end"]
        self.tok_pad = vocab["pad"]
        self.num_tokens = arch["num_tokens"]
        self.threshold = float(self.bundle["threshold"])

        self.parser = Drain(**self.bundle["parser_cfg"])
        for msg in self.bundle["training_messages"]:
            self.parser.add_log_message(msg)

        self.model = CausalLogTransformer(**arch)
        state = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state)
        self.model.eval()
        self.ce = nn.CrossEntropyLoss(ignore_index=self.tok_pad, reduction="none")

    def _make_windows(self, seq: list[int]) -> list[list[int]]:
        if len(seq) <= self.ctx_len + 1:
            return [seq]
        wins, pos = [], 0
        while pos < len(seq) - 1:
            end = min(len(seq), pos + self.ctx_len + 1)
            wins.append(seq[pos:end])
            if end == len(seq):
                break
            pos += self.stride
        return wins

    def score_masked_messages(self, masked_messages: list[str]) -> dict:
        tokens = []
        for msg in masked_messages:
            cluster = self.parser.match(msg, full_search_strategy="fallback")
            tokens.append(cluster.cluster_id if cluster else self.tok_unknown)
        seq = [self.tok_start, *tokens, self.tok_end]
        wins = self._make_windows(seq)
        xb = torch.tensor(
            [w[:-1] + [self.tok_pad] * (self.ctx_len - (len(w) - 1)) for w in wins],
            dtype=torch.long,
        )
        yb = torch.tensor(
            [w[1:] + [self.tok_pad] * (self.ctx_len - (len(w) - 1)) for w in wins],
            dtype=torch.long,
        )
        with torch.no_grad():
            logits = self.model(xb)
            nlls = (
                self.ce(logits.view(-1, self.num_tokens), yb.view(-1))
                .view(xb.size(0), -1)
                .tolist()
            )
        pos_nlls = [
            v for row_nll, row_y in zip(nlls, yb.tolist()) for v, t in zip(row_nll, row_y) if t != self.tok_pad
        ]
        n = len(masked_messages)
        score = max(pos_nlls) - math.log(max(1, n))
        return {
            "length": n,
            "score": score,
            "prediction": int(score >= self.threshold),
            "threshold": self.threshold,
        }


def verify_parity(bundle_path: Path, checkpoint_path: Path) -> None:
    detector = FrozenHDFSDetector(bundle_path, checkpoint_path)
    samples = detector.bundle.get("sample_parity", [])
    if not samples:
        raise ValueError("No sample_parity blocks found in frozen_bundle.json")
    for sample in samples:
        local = detector.score_masked_messages(sample["masked_messages"])
        diff = abs(local["score"] - sample["score"])
        assert local["length"] == sample["length"], f"Length mismatch on {sample['block_id']}"
        assert local["prediction"] == sample["prediction"], (
            f"Decision mismatch on {sample['block_id']}: {local['prediction']} != {sample['prediction']}"
        )
        assert diff < 1e-4, f"Score mismatch on {sample['block_id']}: diff={diff}"
        print(
            f"PASS block={sample['block_id']} length={local['length']} "
            f"kaggle_score={sample['score']:.6f} local_score={local['score']:.6f} "
            f"diff={diff:.2e} pred={local['prediction']}"
        )


def main():
    parser = argparse.ArgumentParser(description="HDFS_v1 frozen Transformer inference & parity check.")
    parser.add_argument("--bundle", type=Path, default=ROOT / "frozen_bundle.json")
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "transformer_val.pt")
    parser.add_argument("--verify-parity", action="store_true")
    args = parser.parse_args()
    if args.verify_parity:
        verify_parity(args.bundle, args.checkpoint)


if __name__ == "__main__":
    main()
