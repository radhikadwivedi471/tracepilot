def step_with_retry(step, batch_size: int) -> bool:
    return step(batch_size)
