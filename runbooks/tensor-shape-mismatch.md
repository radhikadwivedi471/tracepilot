# Runbook: Tensor Shape Mismatch

## Symptoms

- `RuntimeError: mat1 and mat2 shapes cannot be multiplied`
- `RuntimeError: The size of tensor a (...) must match the size of tensor b (...)`
- `RuntimeError: shape '[...]' is invalid for input of size ...`
- `Expected input batch_size (...) to match target batch_size (...)`
- `ValueError: Expected 4D input (got 3D input)` or `tensors must have same number of dimensions`
- Validation or loss crashes only after a DataLoader or model architecture change.

## Triage

1. Identify the failing operation and tensor names from the traceback.
2. Print shapes immediately before the failing line: `print(x.shape, y.shape)`.
3. Confirm the feature dimension expected by `nn.Linear(in_features, out_features)` matches the last dimension of its input.
4. Check whether the input is `[batch, features]`, `[batch, seq, features]`, or `[batch, channels, height, width]`.
5. Compare model output shape with the target shape expected by the loss function.

## Common Fixes

- Linear layer input width: change `in_features` to match the actual flattened feature size.
- Missing flatten: add `x = x.view(x.size(0), -1)` or `torch.flatten(x, start_dim=1)` before a linear layer.
- Convolution input: permute NHWC to NCHW when data comes from channels-last sources.
- Classification loss: use `CrossEntropyLoss` with logits `[batch, classes]` and target indices `[batch]`; do not pass softmax probabilities.
- Regression loss: ensure prediction and target shapes match, for example `pred.squeeze(-1)` when target is `[batch]`.
- Batch dimension: avoid dropping the batch dimension with `squeeze()` without specifying a dimension.

## Verification

Add a regression test with a tiny synthetic tensor that exercises the failing forward pass. Assert the output shape, the loss value is finite, and run the original failing command again.
