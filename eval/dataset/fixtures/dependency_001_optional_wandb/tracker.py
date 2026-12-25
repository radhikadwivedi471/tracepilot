import wandb


def start_run(project: str) -> str:
    run = wandb.init(project=project)
    return run.name or project
