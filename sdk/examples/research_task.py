"""Run only after the owner explicitly grants the research profile display."""
from liquid_island import TaskBridge

def train(epochs, train_one_epoch):
    with TaskBridge("research", interval=2) as bridge:
        with bridge.task("轨道意图识别训练", total=epochs) as task:
            for epoch in range(epochs):
                # Long epochs: connect task.heartbeat to an existing batch
                # callback if the training loop supports it (no worker thread).
                train_one_epoch(epoch)
                task.update(epoch+1, f"Epoch {epoch+1}/{epochs}")

def compile_project(run_build):
    with TaskBridge("research") as bridge:
        with bridge.task("编译项目") as task:
            run_build()  # no arbitrary execution request is received from Island
            task.update(1, "编译结束")
