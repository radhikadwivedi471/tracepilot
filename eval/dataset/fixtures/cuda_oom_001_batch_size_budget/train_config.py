GPU_MEMORY_MB = 4096
BYTES_PER_SAMPLE_MB = 8


def batch_size_for_memory(configured_batch_size: int) -> int:
    return configured_batch_size
