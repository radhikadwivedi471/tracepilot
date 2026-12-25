def collect_predictions(outputs):
    predictions = []
    for logits in outputs:
        predictions.append(logits.max(dim=-1).values)
    return predictions
