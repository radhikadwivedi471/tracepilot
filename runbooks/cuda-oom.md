# Runbook: CUDA Out of Memory (OOM)

## Symptoms

- `torch.cuda.OutOfMemoryError: CUDA out of memory`
- `CUDA error: out of memory` or `CUBLAS_STATUS_ALLOC_FAILED`
- `Tried to allocate ... GiB` followed by `GPU 0 has a total capacity of ...`
- Container killed with exit code 137 or `OOMKilled` by the Linux kernel
- Host RAM exhaustion rather than GPU VRAM exhaustion reported by the scheduler.

## Triage

1. Determine whether memory is exhausted on the GPU (CUDA OOM) or host RAM (cgroup OOMKilled / exit 137).
2. Note the requested allocation size and the free/total GPU memory from the log.
3. Check batch size, sequence length, image resolution, model size, and number of DataLoader workers.
4. Look for tensors kept alive across iterations: accumulated losses, stored outputs, or graphs retained during evaluation.
5. Check whether evaluation runs under `torch.no_grad()` or `torch.inference_mode()`.

## Common Fixes

- Reduce per-device batch size and compensate with gradient accumulation.
- Enable mixed precision (`torch.autocast` / AMP) and `GradScaler` for training.
- Use gradient checkpointing for large transformers or ResNet-style models.
- Release intermediate tensors with `del` and call `torch.cuda.empty_cache()` only between phases, not inside the hot loop.
- Use `optimizer.zero_grad(set_to_none=True)` and avoid appending loss tensors to Python lists without `.detach()`.
- For host OOM: reduce DataLoader workers, shared memory usage, or container memory limits.
- For inference: use `torch.inference_mode()`, smaller chunks, or CPU offloading.

## Verification

Re-run the failing command with the reduced memory configuration. Confirm `torch.cuda.max_memory_allocated()` stays below device capacity and that the step completes without exit code 137.
