"""Export Maia-3 separately from the ResNet path and verify legal-policy parity."""

import copy
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from .human_policy import legal_indices


class PolicyOutputs(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, tokens, self_elos, opponent_elos):
        policy, wdl, _ = self.model(tokens, self_elos, opponent_elos)
        return policy, wdl


class ExportRMSNorm(torch.nn.Module):
    """ONNX opset 17 representation of PyTorch RMSNorm, used only on the export copy."""

    def __init__(self, source):
        super().__init__()
        self.weight = source.weight
        self.eps = source.eps if source.eps is not None else torch.finfo(source.weight.dtype).eps

    def forward(self, x):
        return x * torch.rsqrt(x.square().mean(dim=-1, keepdim=True) + self.eps) * self.weight


def export_copy(model):
    result = copy.deepcopy(model).cpu().eval()
    for module in list(result.modules()):
        for name, child in list(module.named_children()):
            if isinstance(child, torch.nn.RMSNorm):
                setattr(module, name, ExportRMSNorm(child))
    return PolicyOutputs(result)


class MaiaOnnxPolicy:
    def __init__(self, path, encoder):
        self.name = "maia3-5m-onnx"
        self.encoder = encoder
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

    def logits(self, rows):
        feeds = {name: tensor.cpu().numpy() for name, tensor in
                 zip(("tokens", "self_elos", "opponent_elos"), self.encoder.inputs(rows), strict=True)}
        output = self.session.run(["policy"], feeds)[0]
        return [output[i, legal_indices(row.board)] for i, row in enumerate(rows)]


def export_policy(policy, path: str, validation) -> dict:
    if not validation:
        raise ValueError("export parity requires validation positions")
    old_device = policy.cfg.device
    policy.model.cpu().eval()
    policy.cfg.device = "cpu"
    fastpath = torch.backends.mha.get_fastpath_enabled()
    try:
        # ONNX does not support PyTorch's fused native MultiheadAttention operator.
        torch.backends.mha.set_fastpath_enabled(False)
        torch.onnx.export(export_copy(policy.model), policy.inputs(validation[:1]), path,
                          input_names=["tokens", "self_elos", "opponent_elos"], output_names=["policy", "wdl"],
                          dynamic_axes={name: {0: "batch"} for name in
                                        ("tokens", "self_elos", "opponent_elos", "policy", "wdl")},
                          opset_version=17, dynamo=False)
        deployed = MaiaOnnxPolicy(path, policy)
        max_error, agreements, count = 0.0, 0, 0
        for at in range(0, len(validation), 16):
            rows = validation[at:at + 16]
            native, exported = policy.logits(rows), deployed.logits(rows)
            for a, b in zip(native, exported, strict=True):
                np.testing.assert_allclose(a, b, rtol=1e-3, atol=2e-3)
                max_error = max(max_error, float(np.max(np.abs(a - b))))
                agreements += int(a.argmax() == b.argmax())
                count += 1
        if agreements != count:
            raise ValueError("ONNX changed the most likely legal move on validation positions")
        return {"format": "onnx-fp32", "bytes": Path(path).stat().st_size,
                "parityPositions": count, "maxLegalLogitError": max_error, "top1Agreement": agreements / count}
    finally:
        torch.backends.mha.set_fastpath_enabled(fastpath)
        policy.cfg.device = old_device
        policy.model.to(old_device)
