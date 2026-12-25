def evaluate_batches(model, batches):
    total = 0
    for batch in batches:
        logits = model(batch)
        total += int(logits.sum().item())
    return total
