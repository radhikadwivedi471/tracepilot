export interface SampleScenario {
  id: "cuda-oom" | "shape-mismatch" | "config-import";
  title: string;
  detail: string;
  fileName: string;
  log: string;
}

const CUDA_OOM_LOG = [
  "============================= test session starts ==============================",
  "platform linux -- Python 3.11.9, pytest-8.3.3, pluggy-1.5.0",
  "rootdir: /workspace/vision-classifier",
  "collecting ... collected 8 items",
  "",
  "tests/test_trainer.py ...F                                              [100%]",
  "",
  "=================================== FAILURES ===================================",
  "__________________________ test_validation_step_batch __________________________",
  "tests/test_trainer.py:48: in test_validation_step_batch",
  "    trainer.validation_step(batch, batch_idx=0)",
  "train.py:52: in train_one_epoch",
  "    loss.backward()",
  "/opt/venv/lib/python3.11/site-packages/torch/_tensor.py:522: in backward",
  "    torch.autograd.backward(self, gradient, retain_graph, create_graph, inputs=inputs)",
  "",
  "E   RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB. GPU 0 has a",
  "E   total capacity of 15.77 GiB of which 412.50 MiB is free. Process 14231 has 14.82 GiB",
  "E   memory in use. Of the allocated memory 14.31 GiB is allocated by PyTorch, and",
  "E   169.71 MiB is reserved by PyTorch but unallocated. If reserved but unallocated memory",
  "E   is large try setting PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True to avoid",
  "E   fragmentation. See documentation for Memory Management",
  "E   (https://pytorch.org/docs/stable/notes/cuda.html#environment-variables)",
  "",
  "=========================== short test summary info ============================",
  "FAILED tests/test_trainer.py::test_validation_step_batch - RuntimeError: CUDA out of memory.",
  "========================= 1 failed, 3 passed in 6.84s ==========================",
  "ERROR: Job failed: exit code 1",
].join("\n");

const SHAPE_MISMATCH_LOG = [
  "============================= test session starts ==============================",
  "platform linux -- Python 3.11.9, pytest-8.3.3, pluggy-1.5.0",
  "rootdir: /workspace/vision-classifier",
  "",
  "=================================== FAILURES ===================================",
  "__________________________ test_forward_batch_shape ____________________________",
  "train.py:24: in <module>",
  "    logits = model(batch)",
  "classifier.py:9: in forward",
  "    return self.net(x)",
  "/opt/venv/lib/python3.11/site-packages/torch/nn/modules/linear.py:117: in forward",
  "    return F.linear(input, self.weight, self.bias)",
  "",
  "RuntimeError: mat1 and mat2 shapes cannot be multiplied (32x784 and 1568x128)",
  "",
  "========================= 1 failed, 3 passed in 1.92s ==========================",
  "ERROR: Job failed: exit code 1",
].join("\n");

const CONFIG_IMPORT_LOG = [
  "============================= test session starts ==============================",
  "platform linux -- Python 3.11.9, pytest-8.3.3, pluggy-1.5.0",
  "rootdir: /workspace/vision-classifier",
  "",
  "=================================== FAILURES ===================================",
  "_____________________________ test_start_training ______________________________",
  "train.py:3: in <module>",
  "    from tracker import start_run",
  "tracker.py:1: in <module>",
  "    import wandb",
  "",
  "E   ModuleNotFoundError: No module named 'wandb'",
  "E   WARNING: Missing required environment variable: WANDB_API_KEY",
  "",
  "========================= 1 failed, 3 passed in 0.84s ==========================",
  "ERROR: Job failed: exit code 1",
].join("\n");

export const SAMPLE_SCENARIOS: SampleScenario[] = [
  {
    id: "cuda-oom",
    title: "PyTorch CUDA OOM",
    detail: "train.py memory overflow",
    fileName: "cuda-oom.log",
    log: CUDA_OOM_LOG,
  },
  {
    id: "shape-mismatch",
    title: "Tensor Shape Mismatch",
    detail: "mat1 and mat2 shapes cannot be multiplied",
    fileName: "shape-mismatch.log",
    log: SHAPE_MISMATCH_LOG,
  },
  {
    id: "config-import",
    title: "Config / Import Failure",
    detail: "ModuleNotFoundError / missing env variable",
    fileName: "import-failure.log",
    log: CONFIG_IMPORT_LOG,
  },
];

export const SAMPLE_REPO_PATH = ".";
