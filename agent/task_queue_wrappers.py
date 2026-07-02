
# ══════════════════════════════════════════════════════════════════════════════
#  WRAPPER FUNCTIONS for main.py compatibility
# ══════════════════════════════════════════════════════════════════════════════

def smart_agent(parameters: dict, player=None, speak=None) -> str:
    """Drop-in replacement for agent_task in main.py _execute_tool."""
    queue = get_queue()
    goal = str(parameters.get("goal", "")).strip()
    action = str(parameters.get("action", "start")).lower().strip()
    task_id = str(parameters.get("task_id", "")).strip()
    
    if action in ("start", "run", "new") or (goal and not task_id):
        if not goal:
            return "Please provide a goal for the task."
        task_id = queue.submit(goal)
        return f"✅ Task started: {task_id}"
    
    elif action == "list":
        return list_tasks()
    
    elif action in ("status", "get"):
        if not task_id:
            return "Please provide a task_id."
        return get_task_result(task_id)
    
    elif action == "cancel":
        if not task_id:
            return "Please provide a task_id."
        queue.cancel(task_id)
        return f"✅ Task {task_id} cancelled."
    
    else:
        return f"Unknown action: {action}"


def list_tasks() -> str:
    """List all tasks."""
    queue = get_queue()
    statuses = queue.get_all_statuses()
    if not statuses:
        return "No tasks."
    lines = ["📋 Tasks:"]
    for task_id, status in sorted(statuses.items())[:10]:
        icon = "✅" if status == "complete" else "❌" if status == "failed" else "🔄"
        lines.append(f"{icon} {task_id}: {status}")
    return "\n".join(lines)


def get_task_result(task_id: str) -> str:
    """Get task status/result."""
    queue = get_queue()
    status = queue.get_status(task_id)
    if not status:
        return f"Task {task_id} not found."
    return f"Task {task_id}: {status}"
