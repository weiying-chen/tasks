#!/usr/bin/env python3
import argparse
import calendar
import json
import os
import re
import select
import subprocess
import sys
import termios
import time
import tty
from datetime import datetime, timezone, timedelta
from pathlib import Path

from task_deadline import task_base_created_local, task_deadline_local
from task_stages import (
    get_task_assignee,
    get_task_stage,
    get_task_start_at,
    get_task_type,
    get_task_work_minutes,
)
from create_message import (
    aggregate_extensions,
    final_deadline_local,
    format_message_date,
    is_self_owned_task,
    parse_deadline_transition_message,
    parse_task_assignment_task_name,
    parse_short_clip_task_name,
)
from text_to_json import (
    format_known_program_pipe_titles,
    next_numeric_task_id,
    normalize_task_shape,
    resolve_subs_assigner,
)
from task_titles import extract_subs_task_name
from work_time import add_work_minutes, next_work_start, shift_deadline_to_workday, work_minutes_between

TZ_TAIPEI = timezone(timedelta(hours=8))
WORK_BLOCKS = (
    ((8, 0), (12, 0)),
    ((13, 0), (17, 0)),
)
RESET = '\x1b[0m'
BOLD = '\x1b[1m'
YELLOW = '\x1b[33m'   # theme yellow
GREEN = '\x1b[32m'    # theme green
RED = '\x1b[31m'      # terminal red (git-style error emphasis)
BLUE = '\x1b[34m'     # theme blue
MAGENTA = '\x1b[35m'  # ANSI magenta (matches repo-sync DIRTY)
STATUS_TTL_SECONDS = 4.0
SUBS_DEADLINE_EXTENSION_MESSAGE_COPIED_STATUS = "Success: Subs deadline extension message copied to clipboard"
SUBS_COMPLETION_MESSAGE_COPIED_STATUS = "Success: Subs completion message copied to clipboard"
SUBS_SUMMARY_MESSAGE_COPIED_STATUS = "Success: Task assignment message copied to clipboard"
CONFIRM_DEADLINE_EXTENSION_STATUS = "Success: Confirm deadline extension checked"
SUBS_INITIATION_MESSAGE_COPIED_STATUS = "Success: Subs initiation message copied to clipboard"
NEWS_COMPLETION_MESSAGE_COPIED_STATUS = "Success: News completion message copied to clipboard"
POSTS_COMPLETION_MESSAGE_COPIED_STATUS = "Success: Posts completion message copied to clipboard"
SUBS_DRAFT_SUBMISSION_MESSAGE_COPIED_STATUS = "Success: Subs draft submission message copied to clipboard"
SUBS_FINAL_SUBMISSION_MESSAGE_COPIED_STATUS = "Success: Subs final submission message copied to clipboard"
HANDOFF_MESSAGE_COPIED_STATUS = "Success: Task handed off and assignment message copied to clipboard"
MONTHLY_REVIEW_SUBMITTED_STATUS = "Success: Monthly review marked as submitted"
REVIEW_REMINDER_DAYS = 5
STATUS_LABEL_COLORS = {
    "Success": GREEN,
    "Warning": YELLOW,
    "Error": RED,
}

PERSONAL_ACTIONS = ("t", "h", "e", "f", "v", "r", "q")
COWORKER_ACTIONS = ("t", "a", "s", "d", "q")
ALL_ACTIONS = ("t", "h", "a", "s", "e", "f", "d", "v", "m", "r", "x", "p", "n", "q")


def review_state_path() -> Path:
    configured = os.environ.get("TASKS_REVIEW_STATE")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "state" / "tasks" / "monthly-review.json"


def review_month(now_local: datetime) -> str:
    return now_local.strftime("%Y-%m")


def monthly_review_due_date(now_local: datetime) -> datetime:
    last_day = calendar.monthrange(now_local.year, now_local.month)[1]
    return now_local.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)


def monthly_review_pending(
    now_local: datetime, submitted_review_months: set[str]
) -> bool:
    due = monthly_review_due_date(now_local)
    first_reminder_day = due.day - REVIEW_REMINDER_DAYS + 1
    return (
        now_local.day >= first_reminder_day
        and review_month(now_local) not in submitted_review_months
    )


def load_submitted_review_months(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    submitted = data.get("submitted") if isinstance(data, dict) else None
    if not isinstance(submitted, list):
        return set()
    return {value for value in submitted if isinstance(value, str) and value}


def mark_monthly_review_submitted(path: Path, now_local: datetime) -> None:
    submitted = load_submitted_review_months(path)
    submitted.add(review_month(now_local))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"submitted": sorted(submitted)}, indent=2) + "\n",
        encoding="utf-8",
    )


def fmt_work(minutes: int | None) -> str:
    if not isinstance(minutes, int):
        return '-'
    h = minutes // 60
    m = minutes % 60
    if h > 0 and m > 0:
        return f'{h}h {m}m'
    if h > 0:
        return f'{h}h'
    return f'{m}m'


def detect_action_mode(input_file: str | None = None) -> str:
    filename = Path(str(input_file or "tasks.json")).name
    if filename == "tasks_coworkers.json":
        return "coworker"
    if filename == "tasks.json":
        return "personal"
    return "all"


def allowed_actions_for_mode(mode: str) -> tuple[str, ...]:
    if mode == "coworker":
        return COWORKER_ACTIONS
    if mode == "personal":
        return PERSONAL_ACTIONS
    return ALL_ACTIONS


def build_actions_line(
    input_file: str | None = None,
    selected_task: dict | None = None,
    review_pending: bool = False,
    can_go_previous: bool = False,
    can_go_next: bool = False,
    has_past_extensions: bool = False,
    show_past_extensions: bool = False,
    compact: bool = False,
    shortcuts_screen: bool = False,
) -> str:
    mode = detect_action_mode(input_file)
    allowed = set(allowed_actions_for_mode(mode))
    allowed.discard("v")
    if can_go_previous:
        allowed.add("p")
    if can_go_next:
        allowed.add("n")
    if has_past_extensions:
        allowed.add("x")
    if "f" in allowed and latest_news_extension(selected_task) is None:
        allowed.discard("f")
    if "h" in allowed and not can_handoff_task(selected_task, input_file=input_file):
        allowed.discard("h")
    if build_message_target_options(selected_task, input_file=input_file):
        allowed.add("m")
    if not review_pending:
        allowed.discard("r")
    labels = {
        "t": color('create ', MAGENTA) + color('t', GREEN) + color('ask', MAGENTA),
        "h": color('h', GREEN) + color('andoff', MAGENTA),
        "a": color('set ', MAGENTA) + color('a', GREEN) + color('ssignee', MAGENTA),
        "c": color('set start time', MAGENTA) + color(' (c)', GREEN),
        "s": (
            color('set ', MAGENTA) + color('s', GREEN) + color('tart time', MAGENTA)
            if mode == "coworker"
            else color('add extensions', MAGENTA)
        ),
        "e": color('add ', MAGENTA) + color('e', GREEN) + color('xtensions', MAGENTA),
        "f": color('set news ', MAGENTA) + color('f', GREEN) + color('inish time', MAGENTA),
        "p": color('p', GREEN) + color('revious', MAGENTA),
        "n": color('n', GREEN) + color('ext', MAGENTA),
        "x": (
            color('collapse past e', MAGENTA) + color('x', GREEN) + color('tensions', MAGENTA)
            if show_past_extensions
            else color('e', MAGENTA) + color('x', GREEN) + color('pand past extensions', MAGENTA)
        ),
        "d": color('confirm ', MAGENTA) + color('d', GREEN) + color('eadline extension', MAGENTA),
        "v": color('toggle ', MAGENTA) + color('v', GREEN) + color('iew notes', MAGENTA),
        "m": color('copy ', MAGENTA) + color('m', GREEN) + color('essage', MAGENTA),
        "r": color('mark ', MAGENTA) + color('r', GREEN) + color('eview as submitted', MAGENTA),
        "q": color('q', GREEN) + color('uit', MAGENTA),
    }
    order = [key for key in ALL_ACTIONS if key in allowed and not (mode == "personal" and key == "s")]
    if shortcuts_screen:
        for key in ("p", "n"):
            labels[key] = color("go to ", MAGENTA) + labels[key] + color(" task", MAGENTA)
        return '\n'.join([
            bold("Actions"), "",
            *(labels[key] for key in order),
            color("b", GREEN) + color("ack to task", MAGENTA),
        ])
    if compact:
        shortcuts = [labels[key] for key in ("p", "n") if key in allowed]
        shortcuts.append(color("l", GREEN) + color("ist actions", MAGENTA))
        return color(" | ", MAGENTA).join(shortcuts)
    return color('Actions: ', MAGENTA) + color(' | ', MAGENTA).join(labels[key] for key in order)


def to_local(iso_str: str) -> datetime:
    return datetime.fromisoformat(iso_str.replace('Z', '+00:00')).astimezone(TZ_TAIPEI)


def to_display(dt: datetime) -> str:
    return dt.strftime('%Y-%m-%d %a %H:%M')


def normalize_tasks(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise ValueError('JSON must be an object or array of objects')


def find_latest_task_id(tasks: list[dict]) -> str | None:
    if not tasks:
        return None
    latest = tasks[-1]
    if not isinstance(latest, dict):
        return None
    task_id = latest.get("id")
    if isinstance(task_id, str) and task_id.strip():
        return task_id
    return None


def find_task_by_id(tasks: list[dict], task_id: str) -> dict | None:
    for task in tasks:
        if not isinstance(task, dict):
            continue
        if task.get("id") == task_id:
            return task
    return None


def get_task_program_name(task: dict) -> str:
    name = str(task.get("name") or "").strip()
    if not name:
        return ""
    try:
        _, program_name, _ = parse_task_assignment_task_name(name)
        return program_name
    except ValueError:
        cleaned = re.sub(r"^\s*(?:\d+|[零一二三四五六七八九十百千兩]+)\s*集\s*", "", name)
        return re.split(r"[（(]", cleaned, maxsplit=1)[0].strip()


def find_latest_task_by_program(tasks: list[dict], program: str) -> dict | None:
    expected = program.strip()
    if not expected:
        return None
    for task in reversed(tasks):
        if not isinstance(task, dict):
            continue
        if get_task_program_name(task) == expected:
            return task
    return None


def get_view_task(tasks: list[dict], task_id: str | None = None, program: str | None = None) -> dict | None:
    if task_id:
        return find_task_by_id(tasks, task_id)
    if program:
        return find_latest_task_by_program(tasks, program)
    if not tasks:
        return None
    latest = tasks[-1]
    return latest if isinstance(latest, dict) else None


def task_neighbors(tasks: list[dict], selected: dict, program: str | None = None) -> tuple[str | None, str | None]:
    ids = [
        task["id"] for task in tasks
        if isinstance(task, dict) and isinstance(task.get("id"), str) and task["id"]
        and (not program or get_task_program_name(task) == program.strip())
    ]
    selected_id = selected.get("id")
    if selected_id not in ids:
        return None, None
    index = ids.index(selected_id)
    return (
        ids[index - 1] if index > 0 else None,
        ids[index + 1] if index + 1 < len(ids) else None,
    )


def build_add_to_latest_command(
    script_dir: str,
    parent_id: str,
    target: str = "extensions",
    infile: str | None = None,
) -> list[str]:
    cmd = ["python3", f"{script_dir}/text_to_json.py"]
    if infile:
        cmd.extend(["--infile", infile])
    cmd.extend(["--parent-id", parent_id, "--target", target, "__CLIPBOARD__"])
    return cmd


def build_add_notes_command(script_dir: str, parent_id: str, infile: str | None = None) -> list[str]:
    return build_add_to_latest_command(script_dir, parent_id, "notes", infile)


def build_add_task_command(script_dir: str, infile: str | None = None) -> list[str]:
    cmd = [f"{script_dir}/add_task.sh"]
    if infile:
        cmd.extend(["--file", infile])
    return cmd


def build_assign_coworker_command(script_dir: str, infile: str | None = None, task_id: str | None = None) -> list[str]:
    cmd = ["python3", f"{script_dir}/assign_task.py"]
    if infile:
        cmd.extend(["--infile", infile])
    if task_id:
        cmd.extend(["--task-id", task_id])
    cmd.append("__CLIPBOARD__")
    return cmd


def build_confirm_task_start_command(script_dir: str, infile: str | None = None, task_id: str | None = None) -> list[str]:
    cmd = ["python3", f"{script_dir}/assign_task.py", "--mode", "task-start"]
    if infile:
        cmd.extend(["--infile", infile])
    if task_id:
        cmd.extend(["--task-id", task_id])
    cmd.append("__CLIPBOARD__")
    return cmd


def build_handoff_command(
    script_dir: str,
    source_file: str,
    target_file: str,
    task_id: str,
) -> list[str]:
    return [
        "python3",
        f"{script_dir}/handoff_task.py",
        "--source",
        source_file,
        "--target",
        target_file,
        "--task-id",
        task_id,
        "--print-id",
        "__CLIPBOARD__",
    ]


def build_subs_deadline_extension_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "subs-deadline-extension",
        "--task-id",
        task_id,
    ]


def build_news_completion_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "news-completion",
        "--task-id",
        task_id,
    ]


def build_posts_completion_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "posts-completion",
        "--task-id",
        task_id,
    ]


def build_subs_draft_submission_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "subs-draft-submission",
        "--task-id",
        task_id,
    ]


def build_subs_final_submission_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "subs-final-submission",
        "--task-id",
        task_id,
    ]


def build_subs_completion_message_command(
    script_dir: str,
    infile: str,
    finished_task_id: str,
    next_task_name: str,
    next_assigner: str | None = None,
) -> list[str]:
    cmd = [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "subs-completion",
        "--task-id",
        finished_task_id,
        "--next-task-name",
        next_task_name,
    ]
    if next_assigner:
        cmd.extend(["--next-assigner", next_assigner])
    return cmd


def build_task_assignment_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "task-assignment",
        "--task-id",
        task_id,
    ]


def build_subs_initiation_message_command(script_dir: str, infile: str, task_id: str) -> list[str]:
    return [
        "python3",
        f"{script_dir}/create_message.py",
        "-i",
        infile,
        "--type",
        "subs-initiation",
        "--task-id",
        task_id,
    ]


def copy_to_clipboard(text: str) -> None:
    subprocess.run(["wl-copy"], input=text, text=True, check=True)


def assign_coworker_and_copy_message(
    script_dir: str,
    infile: str,
    task_id: str,
    clipboard_text: str,
) -> str:
    cmd = build_assign_coworker_command(script_dir, infile, task_id)
    cmd[-1] = clipboard_text
    assign_proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=script_dir,
    )
    if assign_proc.returncode != 0:
        raise RuntimeError((assign_proc.stderr or assign_proc.stdout or "Assign failed").strip())
    msg_cmd = build_task_assignment_message_command(script_dir, infile, task_id)
    msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
    if msg_proc.returncode != 0:
        raise RuntimeError((msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip())
    message_text = msg_proc.stdout.strip()
    if not message_text:
        raise RuntimeError("Generated message is empty.")
    copy_to_clipboard(message_text)
    return SUBS_SUMMARY_MESSAGE_COPIED_STATUS


def set_task_start_and_copy_message(
    script_dir: str,
    infile: str,
    task_id: str,
    clipboard_text: str,
) -> str:
    cmd = build_confirm_task_start_command(script_dir, infile, task_id)
    cmd[-1] = clipboard_text
    start_proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=script_dir,
    )
    if start_proc.returncode != 0:
        raise RuntimeError((start_proc.stderr or start_proc.stdout or "Set start time failed").strip())
    msg_cmd = build_subs_initiation_message_command(script_dir, infile, task_id)
    msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
    if msg_proc.returncode != 0:
        raise RuntimeError((msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip())
    message_text = msg_proc.stdout.strip()
    if not message_text:
        raise RuntimeError("Generated message is empty.")
    copy_to_clipboard(message_text)
    return SUBS_INITIATION_MESSAGE_COPIED_STATUS


def handoff_and_copy_message(
    script_dir: str,
    source_file: str,
    target_file: str,
    task_id: str,
    clipboard_text: str,
) -> str:
    cmd = build_handoff_command(script_dir, source_file, target_file, task_id)
    cmd[-1] = clipboard_text
    handoff_proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=script_dir,
    )
    if handoff_proc.returncode != 0:
        raise RuntimeError((handoff_proc.stderr or handoff_proc.stdout or "Handoff failed").strip())
    coworker_task_id = handoff_proc.stdout.strip()
    if not coworker_task_id:
        raise RuntimeError("Handoff did not return a coworker task id.")
    msg_cmd = build_task_assignment_message_command(script_dir, target_file, coworker_task_id)
    msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
    if msg_proc.returncode != 0:
        raise RuntimeError((msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip())
    message_text = msg_proc.stdout.strip()
    if not message_text:
        raise RuntimeError("Generated message is empty.")
    copy_to_clipboard(message_text)
    return HANDOFF_MESSAGE_COPIED_STATUS


def build_confirm_deadline_extension_status(task: dict, clipboard_text: str, now_local: datetime | None = None) -> str:
    if now_local is None:
        now_local = datetime.now(TZ_TAIPEI)
    text = clipboard_text.strip()
    if not text:
        raise ValueError("Clipboard is empty.")
    old_deadline, provided_deadline = parse_deadline_transition_message(text, year=now_local.year)
    computed_deadline = final_deadline_local(task)
    parsed_extension_minutes = parse_deadline_extension_work_minutes(text)
    if old_deadline is not None and parsed_extension_minutes > 0:
        computed_deadline = add_work_minutes(old_deadline, parsed_extension_minutes)
    if provided_deadline == computed_deadline:
        return f"{CONFIRM_DEADLINE_EXTENSION_STATUS} ({format_message_date(computed_deadline)})."
    return (
        f"Warning: Coworker deadline differs (provided {format_message_date(provided_deadline)}, "
        f"computed {format_message_date(computed_deadline)})."
    )


def extract_deadline_extension_subtasks(text: str) -> list[tuple[str, int]]:
    subtasks: list[tuple[str, int]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "deadline" in line.lower():
            continue
        if "做其他事時間是" in line:
            continue
        match = re.match(r"^(.+?)\s+((?:(\d+)(?:小時|時)(?:(\d+)分)?)|(?:(\d+)分))$", line)
        if not match:
            continue
        name = match.group(1).strip()
        hours = int(match.group(3) or 0)
        minutes = int(match.group(4) or match.group(5) or 0)
        total_minutes = hours * 60 + minutes
        if name and total_minutes > 0:
            subtasks.append((name, total_minutes))
    return subtasks


def parse_deadline_extension_work_minutes(text: str) -> int:
    return sum(minutes for _, minutes in extract_deadline_extension_subtasks(text))


def ingest_deadline_extension_subtasks(tasks: list[dict], parent_id: str, clipboard_text: str) -> int:
    parent = find_task_by_id(tasks, parent_id)
    if not isinstance(parent, dict):
        raise ValueError(f"Task id not found: {parent_id}")
    stages = parent.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ValueError("Task has no active stage.")
    active_stage = stages[-1]
    if not isinstance(active_stage, dict):
        raise ValueError("Task has no active stage.")
    extensions = active_stage.get("extensions")
    if not isinstance(extensions, list):
        extensions = []
        active_stage["extensions"] = extensions

    existing_pairs = set()
    for item in extensions:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        minutes = item.get("workMinutes")
        if name and isinstance(minutes, int) and minutes > 0:
            existing_pairs.add((name, minutes))

    inserted = 0
    for name, minutes in extract_deadline_extension_subtasks(clipboard_text):
        if (name, minutes) in existing_pairs:
            continue
        extension = {
            "name": name,
            "workMinutes": minutes,
        }
        extensions.append(extension)
        existing_pairs.add((name, minutes))
        inserted += 1
    return inserted


def parse_next_task_clipboard_payload(clipboard_text: str) -> tuple[str | None, str]:
    text = clipboard_text.strip()
    if not text:
        return None, ""
    pipe_title_name = format_known_program_pipe_titles(text)
    task_name = extract_subs_task_name(text)
    candidate = pipe_title_name or task_name or text
    try:
        resolve_subs_assigner(candidate)
    except ValueError as exc:
        raise ValueError(
            "Clipboard does not contain a recognizable subtitle task name."
        ) from exc
    return None, candidate


def build_notes_target_options(latest_task: dict) -> list[tuple[str, str]]:
    options: list[tuple[str, str]] = []
    latest_id = str(latest_task.get("id") or "").strip()
    latest_name = str(latest_task.get("name") or "(Untitled)").strip()
    if latest_id:
        options.append((latest_id, latest_name))
    for index, extension in enumerate(stage_extension_items(latest_task)):
        extension_name = str(extension.get("name") or "(Untitled)").strip()
        options.append((f"{latest_id}::extension::{index}", f"{extension_name} (extension)"))
    return options


def has_current_deadline_extension_work(task: dict | None, now_local: datetime | None = None) -> bool:
    if not isinstance(task, dict):
        return False
    if task_deadline_local(task) is None:
        return False
    current = now_local or datetime.now(TZ_TAIPEI)
    return bool(aggregate_extensions(task, only_local_date=current.date()))


def has_scheduled_news_extension(task: dict | None) -> bool:
    if not isinstance(task, dict):
        return False
    stages = task.get("stages")
    active_stage = stages[-1] if isinstance(stages, list) and stages else {}
    extensions = active_stage.get("extensions") if isinstance(active_stage, dict) else None
    return any(
        isinstance(item, dict)
        and str(item.get("type") or "").strip().lower() == "news"
        and str(item.get("name") or "").strip()
        and str(item.get("scheduledDate") or "").strip()
        for item in (extensions or [])
    )


def has_posts_extension(task: dict | None) -> bool:
    if not isinstance(task, dict):
        return False
    stages = task.get("stages")
    active_stage = stages[-1] if isinstance(stages, list) and stages else {}
    extensions = active_stage.get("extensions") if isinstance(active_stage, dict) else None
    return any(
        isinstance(item, dict)
        and str(item.get("type") or "").strip().lower() == "posts"
        for item in (extensions or [])
    )


def build_message_target_options(
    latest_task: dict | None = None,
    input_file: str | None = None,
    now_local: datetime | None = None,
) -> list[tuple[str, str]]:
    mode = detect_action_mode(input_file)
    options: list[tuple[str, str]] = []
    if mode != "coworker":
        if has_current_deadline_extension_work(latest_task, now_local=now_local):
            options.append(("subs-deadline-extension", "Subs deadline extension message"))
        options.append(("subs-completion", "Subs completion message"))
    if isinstance(latest_task, dict):
        task_name = str(latest_task.get("name") or "").strip()
        start_at = str(get_task_start_at(latest_task) or "").strip()
        assignee = str(get_task_assignee(latest_task) or "").strip()
        offers_assignment = (mode == "coworker" and bool(assignee)) or (
            mode == "personal" and is_self_owned_task(latest_task)
        )
        if task_name and offers_assignment:
            try:
                parse_task_assignment_task_name(task_name)
            except ValueError:
                pass
            else:
                options.append(("task-assignment", "Task assignment message"))
        offers_initiation = (mode == "coworker" and bool(assignee)) or (
            mode == "personal" and is_self_owned_task(latest_task)
        )
        if start_at and offers_initiation and task_deadline_local(latest_task) is not None:
            options.append(("subs-initiation", "Subs initiation message"))
    if mode != "coworker" and has_scheduled_news_extension(latest_task):
        options.append(("news-completion", "News completion message"))
    if mode != "coworker" and has_posts_extension(latest_task):
        options.append(("posts-completion", "Posts completion message"))
    if isinstance(latest_task, dict) and get_task_type(latest_task) == "subs":
        try:
            parse_short_clip_task_name(str(latest_task.get("name") or ""))
        except ValueError:
            pass
        else:
            stage_name = str(get_task_stage(latest_task) or "translate").strip().lower()
            if mode == "personal":
                options.append(("subs-draft-submission", "Subs draft submission message"))
                options.append(("subs-final-submission", "Subs final submission message"))
            elif mode == "coworker" and stage_name in {"edit", "finalize"}:
                options.append(("subs-final-submission", "Subs final submission message"))
    return options


def can_handoff_task(task: dict | None, input_file: str | None = None) -> bool:
    if detect_action_mode(input_file) != "personal" or not isinstance(task, dict):
        return False
    task_id = str(task.get("id") or "").strip()
    assignee = str(get_task_assignee(task) or "").strip()
    task_assigner = str(task.get("assigner") or "").strip()
    assigned_to_self = assignee.casefold() == "alex chen" or (
        not assignee and task_assigner.casefold() == "alex chen"
    )
    return (
        bool(task_id)
        and assigned_to_self
        and get_task_type(task) == "subs"
        and isinstance(get_task_work_minutes(task), int)
    )


def choose_numbered_option(
    stdin_fd: int,
    render_once_fn,
    title: str,
    options: list[tuple[str, str]],
    invalid_selection_msg: str,
) -> tuple[int | None, str | None, bool]:
    numbered = [
        color(f"{idx}.", GREEN) + color(f" {label}", MAGENTA)
        for idx, (_, label) in enumerate(options, start=1)
    ]
    status = color(bold(title), MAGENTA) + "\n\n" + "\n".join(numbered)
    frame = render_once_fn(status=status)
    sys.stdout.write('\x1b[H\x1b[J')
    sys.stdout.write(frame)
    sys.stdout.flush()
    key = os.read(stdin_fd, 1).decode("utf-8", errors="ignore")
    if key == "q":
        return None, None, True
    if key == "\x1b":
        return None, None, False
    try:
        pick = int(key)
    except ValueError:
        return None, invalid_selection_msg, False
    if not 1 <= pick <= len(options):
        return None, invalid_selection_msg, False
    return pick - 1, None, False


def stage_extension_items(task: dict) -> list[dict]:
    stages = task.get("stages")
    if isinstance(stages, list) and stages:
        active_stage = stages[-1]
        if isinstance(active_stage, dict):
            extensions = active_stage.get("extensions")
            if isinstance(extensions, list):
                return [item for item in extensions if isinstance(item, dict)]
    return []


def latest_news_extension(task: dict | None) -> dict | None:
    if not isinstance(task, dict):
        return None
    return next(
        (
            item for item in reversed(stage_extension_items(task))
            if str(item.get("type") or "").strip().lower() == "news"
        ),
        None,
    )


def parse_news_finish_datetime(value: str, now_local: datetime | None = None) -> datetime:
    text = str(value or "").strip()
    if now_local is None:
        now_local = datetime.now(TZ_TAIPEI)
    if not text:
        return now_local.astimezone(TZ_TAIPEI)

    formats = (
        ("%Y-%m-%d %H:%M", True),
        ("%Y-%m-%dT%H:%M", True),
        ("%m/%d %H:%M", False),
        ("%H:%M", False),
        ("%H", False),
        ("%I:%M %p", False),
        ("%I %p", False),
    )
    for format_string, has_year in formats:
        try:
            parsed = datetime.strptime(text, format_string)
        except ValueError:
            continue
        if format_string == "%m/%d %H:%M":
            parsed = parsed.replace(year=now_local.year)
        elif not has_year:
            parsed = parsed.replace(year=now_local.year, month=now_local.month, day=now_local.day)
        return parsed.replace(tzinfo=TZ_TAIPEI)
    raise ValueError("Use HH:MM, MM/DD HH:MM, or YYYY-MM-DD HH:MM for the finish time.")


def set_latest_news_finish_time(
    task: dict,
    finish_time_text: str | None = None,
    now_local: datetime | None = None,
) -> dict:
    extension = latest_news_extension(task)
    if extension is None:
        raise ValueError("Task has no news extension to update.")
    start_at = str(extension.get("startAt") or "").strip()
    if not start_at:
        raise ValueError("Latest news extension is missing its start time.")
    start_local = to_local(start_at)
    finish_local = parse_news_finish_datetime(finish_time_text, now_local=now_local)
    if finish_local < start_local:
        raise ValueError("Finish time is earlier than the news start time.")
    work_minutes = work_minutes_between(start_local, finish_local)
    if work_minutes <= 0:
        raise ValueError("Finish time produces no working minutes.")

    extension["deadline"] = finish_local.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    extension["workMinutes"] = work_minutes
    return extension


def visible_extension_items(task: dict, now_local: datetime) -> list[dict]:
    all_items = stage_extension_items(task)
    visible: list[dict] = []
    for item in all_items:
        start_at = item.get("startAt")
        if not isinstance(start_at, str) or not start_at.strip():
            visible.append(item)
            continue
        if to_local(start_at).date() == now_local.date():
            visible.append(item)
    return visible


def extension_total_minutes(task: dict) -> int:
    total = 0
    extensions = stage_extension_items(task)
    if extensions:
        for item in extensions:
            minutes = item.get("workMinutes")
            if isinstance(minutes, int) and minutes > 0:
                total += minutes
        return total
    return total


def render_extension_block(
    lines: list[str],
    item: dict,
    now_local: datetime,
    show_subtask_notes: bool,
    show_notes: bool,
    show_subtask_start_time: bool,
) -> None:
    name = str(item.get("name") or "(Untitled)").strip()
    cleaned_notes: list[str] = []
    lines.append(f"Name: {name}")
    task_type = str(item.get("type") or "").strip()
    lines.append(f"Type: {task_type if task_type else '-'}")
    start_at = item.get("startAt")
    created = next_work_start(to_local(start_at)) if isinstance(start_at, str) and start_at.strip() else None
    if show_subtask_start_time:
        lines.append(f"Start time: {to_display(created) if created else '-'}")
    minutes = item.get("workMinutes")
    lines.append(f"Work time: {fmt_work(minutes if isinstance(minutes, int) else None)}")
    if task_type != "custom":
        deadline = to_local(item["deadline"]) if isinstance(item.get("deadline"), str) and item.get("deadline", "").strip() else None
        if deadline is None and created is not None and isinstance(minutes, int) and minutes > 0:
            deadline = add_work_minutes(created, minutes)
        lines.append(f"Deadline: {color(to_display(deadline) if deadline else '-', YELLOW)}")
    if show_notes:
        notes = item.get("notes")
        cleaned_notes = [note.strip() for note in notes if isinstance(note, str) and note.strip()] if isinstance(notes, list) else []
        render_notes_block(lines, "Notes" if not cleaned_notes else f"Notes ({len(cleaned_notes)})", cleaned_notes, show_subtask_notes)
    lines.append("")


def fmt_countdown(now_local: datetime, target: datetime | None) -> str:
    if target is None:
        return '-'
    total_seconds = work_seconds_between(now_local, target)
    total_seconds = max(total_seconds, 0)

    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    return f'{hours}h {minutes}m {seconds}s'


def fmt_resume_hint(now_local: datetime, target: datetime | None) -> str:
    if target is None or target <= now_local:
        return ""
    resume_at = next_work_start(now_local)
    if resume_at <= now_local:
        return ""
    return f" (resumes {to_display(resume_at)})"


def previous_workday_nine(local_dt: datetime) -> datetime:
    cursor = (local_dt - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    while cursor.weekday() >= 5:
        cursor -= timedelta(days=1)
    return cursor


def ask_by_for_deadline(deadline: datetime) -> datetime:
    candidate = deadline.replace(hour=9, minute=0, second=0, microsecond=0)
    if candidate.weekday() < 5 and deadline >= candidate:
        return candidate
    return previous_workday_nine(deadline)


def should_show_next_task_reminder(now_local: datetime, deadline: datetime | None) -> bool:
    if deadline is None:
        return False
    ask_by = ask_by_for_deadline(deadline)
    ask_window_start = ask_by.replace(hour=WORK_BLOCKS[0][0][0], minute=WORK_BLOCKS[0][0][1])
    return now_local < deadline and ask_window_start <= now_local < ask_by


def format_deadline_line(label: str, deadline: datetime | None, now_local: datetime, colored: bool = True) -> str:
    value = to_display(deadline) if deadline else "-"
    reminder = " (ask for another task)" if deadline and should_show_next_task_reminder(now_local, deadline) else ""
    if colored:
        value = color(value, YELLOW)
    return f"{label}: {value}{reminder}"


def color(text: str, code: str) -> str:
    return f'{code}{text}{RESET}'


def format_status_text(message: str) -> str:
    label = message.split(":", 1)[0].strip()
    return color(message, STATUS_LABEL_COLORS.get(label, YELLOW))


def build_status_text(label: str, message: str) -> str:
    return format_status_text(f"{label}: {message}")


def bold(text: str) -> str:
    return f'{BOLD}{text}{RESET}'


def work_seconds_between(start: datetime, end: datetime) -> int:
    if start == end:
        return 0
    if start > end:
        return -work_seconds_between(end, start)

    def at_local_time(day: datetime, hm: tuple[int, int]) -> datetime:
        return day.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)

    def is_weekend(day: datetime) -> bool:
        return day.weekday() >= 5

    cursor = start
    seconds = 0
    while cursor < end:
        day = cursor.replace(hour=0, minute=0, second=0, microsecond=0)
        if is_weekend(day):
            cursor = day + timedelta(days=1)
            continue

        progressed = False
        for start_hm, end_hm in WORK_BLOCKS:
            block_start = at_local_time(day, start_hm)
            block_end = at_local_time(day, end_hm)
            if end <= block_start:
                continue
            span_start = max(cursor, block_start)
            span_end = min(end, block_end)
            if span_start < span_end:
                seconds += int((span_end - span_start).total_seconds())
                progressed = True
            if end <= block_end:
                return seconds
        cursor = day + timedelta(days=1)
        if not progressed and cursor <= day:
            break

    return seconds


def clean_notes(task: dict) -> list[str]:
    notes = task.get("notes")
    if not isinstance(notes, list):
        return []
    return [note.strip() for note in notes if isinstance(note, str) and note.strip()]


def render_notes_block(lines: list[str], title: str, notes: list[str], show_notes: bool) -> None:
    if not notes:
        if title == "Notes":
            lines.append("Notes: -")
        return
    lines.append(title)
    if show_notes:
        lines.append('')
        for note in notes:
            lines.append(f'• {note}')
        lines.append('')


def render_task_block(
    lines: list[str],
    task: dict,
    now_local: datetime,
    level: int,
    show_subtask_notes: bool,
    show_notes: bool,
    show_subtask_assignment_fields: bool,
    monthly_review_reminder: str | None = None,
    show_past_extensions: bool = False,
    past_items: list[dict] | None = None,
) -> None:
    created_base = task_base_created_local(task)
    created = next_work_start(created_base) if created_base is not None else None
    deadline = task_deadline_local(task, now_local=now_local)
    work_minutes = get_task_work_minutes(task)
    task_type = get_task_type(task)
    task_stage = get_task_stage(task)
    assignee = get_task_assignee(task)
    assigner = task.get("assigner")

    name = task.get("name") or "(Untitled)"

    if level > 2:
        lines.append(f'Name: {name}')
        lines.append(f'Type: {task_type if isinstance(task_type, str) and task_type.strip() else "-"}')
        if show_subtask_assignment_fields:
            lines.append(f'Stage: {task_stage if isinstance(task_stage, str) and task_stage.strip() else "-"}')
            lines.append(f'Assigner: {assigner if isinstance(assigner, str) and assigner.strip() else "-"}')
            lines.append(f'Assignee: {assignee if isinstance(assignee, str) and assignee.strip() else "-"}')
        lines.append(f'Work time: {fmt_work(work_minutes)}')
        if task_type != "custom":
            lines.append(f'Deadline: {color(to_display(deadline) if deadline else "-", YELLOW)}')
        if show_notes:
            notes = clean_notes(task)
            render_notes_block(lines, "Notes" if not notes else f'Notes ({len(notes)})', notes, show_subtask_notes)
        if not lines or lines[-1] != '':
            lines.append('')
    else:
        if monthly_review_reminder:
            lines.append(color(monthly_review_reminder, YELLOW))
            lines.append('')
        lines.append(bold('Task'))
        lines.append('')
        lines.append(f'Name: {name}')
        lines.append(f'Type: {task_type if isinstance(task_type, str) and task_type.strip() else "-"}')
        lines.append(f'Stage: {task_stage if isinstance(task_stage, str) and task_stage.strip() else "-"}')
        lines.append(f'Assigner: {assigner if isinstance(assigner, str) and assigner.strip() else "-"}')
        lines.append(f'Assignee: {assignee if isinstance(assignee, str) and assignee.strip() else "-"}')
        lines.append(f'Start time: {to_display(created) if created else "-"}')
        lines.append(f'Work time: {fmt_work(work_minutes)}')

        extended = None
        extension_minutes = extension_total_minutes(task)
        if deadline and extension_minutes > 0:
            extended = add_work_minutes(shift_deadline_to_workday(deadline), extension_minutes)
        if extended:
            lines.append(f'Deadline: {to_display(deadline) if deadline else "-"}')
            lines.append(format_deadline_line("Extended deadline", extended, now_local))
            countdown = fmt_countdown(now_local, extended)
            resume_hint = fmt_resume_hint(now_local, extended)
            lines.append(f'Work time left: {color(countdown, GREEN)}{resume_hint}')
        else:
            lines.append(format_deadline_line("Deadline", deadline, now_local))
            countdown = fmt_countdown(now_local, deadline)
            resume_hint = fmt_resume_hint(now_local, deadline)
            lines.append(f'Work time left: {color(countdown, GREEN)}{resume_hint}')
        if show_notes:
            notes = clean_notes(task)
            render_notes_block(lines, "Notes" if not notes else bold(f'Notes ({len(notes)})'), notes, True)
        extension_items = visible_extension_items(task, now_local)
        if extension_items:
            lines.append('')
            lines.append(bold(f'Extensions ({len(extension_items)})'))
            lines.append('')
            for item in extension_items:
                render_extension_block(
                    lines,
                    item,
                    now_local,
                    show_subtask_notes,
                    show_notes,
                    show_subtask_assignment_fields,
                )
        if past_items:
            if lines[-1] != "":
                lines.append("")
            lines.append(bold(f"Past extensions ({len(past_items)})"))
            if show_past_extensions:
                lines.append("")
                for item in past_items:
                    render_extension_block(
                        lines, item, now_local, show_subtask_notes,
                        show_notes, show_subtask_assignment_fields,
                    )


def build_task_view(
    tasks: list[dict],
    task_id: str | None = None,
    program: str | None = None,
    now_local: datetime | None = None,
    status: str = "",
    show_subtask_notes: bool = False,
    input_file: str | None = None,
    submitted_review_months: set[str] | None = None,
    show_navigation: bool = False,
    show_past_extensions: bool = False,
    show_shortcuts: bool = False,
) -> str:
    if now_local is None:
        now_local = datetime.now(TZ_TAIPEI)

    lines: list[str] = []
    if not tasks:
        lines.append(color('No tasks', YELLOW))
        return '\n'.join(lines) + '\n'

    selected = get_view_task(tasks, task_id=task_id, program=program)
    if not isinstance(selected, dict):
        if program:
            lines.append(build_status_text("Error", f"No task found for program: {program}"))
        else:
            lines.append(color('Selected task is invalid', YELLOW))
        return '\n'.join(lines) + '\n'

    mode = detect_action_mode(input_file)
    show_notes = mode != "coworker"
    show_subtask_assignment_fields = mode != "coworker"
    review_pending = mode == "personal" and monthly_review_pending(
        now_local, submitted_review_months or set()
    )
    review_reminder = None
    if review_pending:
        due = monthly_review_due_date(now_local)
        review_reminder = (
            f"Monthly review due by {due.strftime('%Y-%m-%d')} "
            "(not yet submitted)"
        )
    past_items = [
        item for item in stage_extension_items(selected)
        if isinstance(item.get("startAt"), str) and item["startAt"].strip()
        and to_local(item["startAt"]).date() < now_local.date()
    ]
    render_task_block(
        lines,
        selected,
        now_local,
        2,
        show_subtask_notes,
        show_notes,
        show_subtask_assignment_fields,
        review_reminder,
        show_past_extensions=show_past_extensions,
        past_items=past_items,
    )
    if status:
        if not lines or lines[-1] != '':
            lines.append('')
        lines.append(status)
    if not lines or lines[-1] != '':
        lines.append('')
    previous_id, next_id = task_neighbors(tasks, selected, program) if show_navigation else (None, None)
    actions = build_actions_line(
        input_file, selected_task=selected, review_pending=review_pending,
        can_go_previous=previous_id is not None, can_go_next=next_id is not None,
        has_past_extensions=show_navigation and bool(past_items),
        show_past_extensions=show_past_extensions,
        compact=show_navigation,
        shortcuts_screen=show_shortcuts,
    )
    if show_shortcuts:
        return actions + "\n"
    lines.append(actions)
    return '\n'.join(lines).rstrip() + '\n'


def build_latest_view(
    tasks: list[dict],
    now_local: datetime | None = None,
    status: str = "",
    show_subtask_notes: bool = False,
    input_file: str | None = None,
    program: str | None = None,
    submitted_review_months: set[str] | None = None,
) -> str:
    return build_task_view(
        tasks,
        program=program,
        now_local=now_local,
        status=status,
        show_subtask_notes=show_subtask_notes,
        input_file=input_file,
        submitted_review_months=submitted_review_months,
    )


def resolve_input_path(input_file: str | None = None, fake_script: Path | None = None) -> Path:
    script_file = fake_script or Path(__file__)
    if input_file:
        candidate = Path(input_file).expanduser()
        if candidate.is_absolute():
            return candidate
        return script_file.resolve().parent / candidate
    return script_file.resolve().parent / 'tasks.json'


ACTION_DEBOUNCE_SECONDS = 0.5


def should_accept_action(
    action: bytes,
    previous: tuple[bytes, float] | None,
    now: float,
) -> bool:
    if previous is None:
        return True
    previous_action, previous_at = previous
    return action != previous_action or now - previous_at >= ACTION_DEBOUNCE_SECONDS


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--file', help='input JSON path relative to script dir or absolute path')
    parser.add_argument('--id', help='specific task id to view instead of latest')
    parser.add_argument('--program', help='show latest task for this programme name')
    parser.add_argument('--once', action='store_true', help='print once and exit')
    parser.add_argument('--interval', type=float, default=1.0, help='refresh seconds for live mode')
    args = parser.parse_args()

    in_path = resolve_input_path(args.file)
    monthly_review_state = review_state_path()

    show_notes = False
    show_past_extensions = False
    show_shortcuts = False
    input_file = str(in_path.resolve())
    base_allowed_actions = set(allowed_actions_for_mode(detect_action_mode(input_file)))
    selected_id = args.id

    def render_once(status: str = ""):
        data = json.loads(in_path.read_text(encoding='utf-8'))
        tasks = normalize_tasks(data)
        return build_task_view(
            tasks,
            task_id=selected_id,
            program=args.program,
            status=status,
            show_subtask_notes=show_notes,
            input_file=input_file,
            submitted_review_months=load_submitted_review_months(monthly_review_state),
            show_navigation=not args.once,
            show_past_extensions=show_past_extensions,
            show_shortcuts=show_shortcuts,
        )

    if args.once:
        print(render_once(), end='')
        return

    interval = max(0.2, args.interval)
    status = ""
    status_until = 0.0
    last_action: tuple[bytes, float] | None = None
    script_dir = str(Path(__file__).resolve().parent)
    stdin_fd = sys.stdin.fileno()
    old_term = termios.tcgetattr(stdin_fd)
    tty.setcbreak(stdin_fd)
    # Hide cursor in live mode for cleaner redraw.
    sys.stdout.write('\x1b[?25l')
    # Ensure we start from a clean visible frame.
    sys.stdout.write('\x1b[2J\x1b[H')
    sys.stdout.flush()
    try:
        while True:
            visible_status = status if time.time() < status_until else ""
            frame = render_once(status=visible_status)
            # Full-screen redraw avoids stale wrapped rows accumulating.
            sys.stdout.write('\x1b[H\x1b[J')
            sys.stdout.write(frame)
            sys.stdout.flush()
            ready, _, _ = select.select([sys.stdin], [], [], interval)
            if ready:
                ch = os.read(stdin_fd, 1)
                if ch in (b"l", b"?"):
                    show_shortcuts = not show_shortcuts
                    continue
                if ch == b"q":
                    break
                if ch == b"\x1b":
                    # Consume terminal escape sequences so arrow keys do not trigger '['.
                    if select.select([stdin_fd], [], [], 0.03)[0]:
                        prefix = os.read(stdin_fd, 1)
                        if prefix in (b"[", b"O"):
                            while select.select([stdin_fd], [], [], 0.03)[0]:
                                part = os.read(stdin_fd, 1)
                                if not part or b"@" <= part <= b"~":
                                    break
                    else:
                        show_shortcuts = False
                    continue
                if show_shortcuts:
                    if ch == b"b":
                        show_shortcuts = False
                    continue
                if ch in (b"p", b"n", b"[", b"]"):
                    data = json.loads(in_path.read_text(encoding="utf-8"))
                    tasks = normalize_tasks(data)
                    selected = get_view_task(tasks, task_id=selected_id, program=args.program)
                    if selected is not None:
                        previous_id, next_id = task_neighbors(tasks, selected, args.program)
                        destination = previous_id if ch in (b"p", b"[") else next_id
                        if destination:
                            show_past_extensions = False
                            default_task = get_view_task(tasks, task_id=args.id, program=args.program)
                            selected_id = args.id if default_task and default_task.get("id") == destination else destination
                            status = ""
                            status_until = 0.0
                    continue
                action_at = time.monotonic()
                if not should_accept_action(ch, last_action, action_at):
                    continue
                last_action = (ch, action_at)
                if ch == b"x":
                    show_past_extensions = not show_past_extensions
                    continue
                if ch == b"r" and "r" in base_allowed_actions:
                    now_local = datetime.now(TZ_TAIPEI)
                    submitted = load_submitted_review_months(monthly_review_state)
                    if monthly_review_pending(now_local, submitted):
                        mark_monthly_review_submitted(monthly_review_state, now_local)
                        status = format_status_text(MONTHLY_REVIEW_SUBMITTED_STATUS)
                        status_until = time.time() + STATUS_TTL_SECONDS
                    continue
                if ch == b"t" and "t" in base_allowed_actions:
                    try:
                        add_proc = subprocess.run(
                            build_add_task_command(script_dir, input_file),
                            capture_output=True,
                            text=True,
                            cwd=script_dir,
                        )
                        if add_proc.returncode != 0:
                            msg = (add_proc.stderr or add_proc.stdout or "Add failed").strip()
                            status = format_status_text(f"Error: {msg}")
                            status_until = time.time() + STATUS_TTL_SECONDS
                        else:
                            out = (add_proc.stdout or "").strip()
                            if "Warning:" in out:
                                status = out
                                status_until = time.time() + STATUS_TTL_SECONDS
                            else:
                                status = ""
                                status_until = 0.0
                    except Exception as exc:
                        status = format_status_text(f"Error: Add failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"a" and "a" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        selected_id = str(selected_task.get("id") or "").strip() if isinstance(selected_task, dict) else ""
                        if not selected_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        if not clipboard_text.strip():
                            status = format_status_text("Error: Clipboard is empty.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        copied_status = assign_coworker_and_copy_message(
                            script_dir,
                            str(in_path.resolve()),
                            selected_id,
                            clipboard_text,
                        )
                        status = format_status_text(copied_status)
                        status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Assign failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"s" and detect_action_mode(input_file) == "coworker" and "s" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        selected_id = str(selected_task.get("id") or "").strip() if isinstance(selected_task, dict) else ""
                        if not selected_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        if not clipboard_text.strip():
                            status = format_status_text("Error: Clipboard is empty.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        copied_status = set_task_start_and_copy_message(
                            script_dir,
                            str(in_path.resolve()),
                            selected_id,
                            clipboard_text,
                        )
                        status = format_status_text(copied_status)
                        status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Set start time failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"e" and detect_action_mode(input_file) != "coworker" and "e" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        selected_id = str(selected_task.get("id") or "").strip() if isinstance(selected_task, dict) else ""
                        if not selected_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        if not clipboard_text.strip():
                            status = format_status_text("Error: Clipboard is empty.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        cmd = build_add_to_latest_command(script_dir, selected_id, "extensions", input_file)
                        cmd[-1] = clipboard_text
                        add_proc = subprocess.run(
                            cmd,
                            capture_output=True,
                            text=True,
                            cwd=script_dir,
                        )
                        if add_proc.returncode != 0:
                            msg = (add_proc.stderr or add_proc.stdout or "Add failed").strip()
                            status = format_status_text(f"Error: {msg}")
                            status_until = time.time() + STATUS_TTL_SECONDS
                        else:
                            status = ""
                            status_until = 0.0
                    except Exception as exc:
                        status = format_status_text(f"Error: Add failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"h" and "h" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding="utf-8"))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        if not can_handoff_task(selected_task, input_file=input_file):
                            status = format_status_text("Error: Selected task cannot be handed off.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        selected_id = str(selected_task.get("id") or "").strip()
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        if not clipboard_text.strip():
                            status = format_status_text("Error: Clipboard is empty.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        coworker_path = in_path.with_name("tasks_coworkers.json")
                        copied_status = handoff_and_copy_message(
                            script_dir,
                            str(in_path.resolve()),
                            str(coworker_path.resolve()),
                            selected_id,
                            clipboard_text,
                        )
                        status = format_status_text(copied_status)
                        status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Handoff failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"f" and "f" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding="utf-8"))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        if not isinstance(selected_task, dict):
                            status = format_status_text("Error: Selected task is invalid.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        if latest_news_extension(selected_task) is None:
                            status = format_status_text("Error: Selected task has no news extension.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        extension = set_latest_news_finish_time(
                            selected_task,
                            now_local=datetime.now(TZ_TAIPEI),
                        )
                        normalized_tasks = [normalize_task_shape(task) for task in tasks if isinstance(task, dict)]
                        in_path.write_text(
                            json.dumps(normalized_tasks, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        updated_task = get_view_task(normalize_tasks(normalized_tasks), task_id=selected_id, program=args.program)
                        deadline = final_deadline_local(updated_task) if isinstance(updated_task, dict) else None
                        deadline_text = format_message_date(deadline) if deadline else "unknown"
                        status = format_status_text(
                            f"Success: Updated latest news work time to {fmt_work(extension['workMinutes'])}; "
                            f"task extended deadline is {deadline_text}."
                        )
                        status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Set latest news finish time failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"N" and "N" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        if not isinstance(selected_task, dict):
                            status = format_status_text("Error: Selected task is invalid.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        latest_task = selected_task
                        latest_id = str(selected_task.get("id") or "").strip()
                        if not latest_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        target_id = latest_id
                        options = build_notes_target_options(latest_task)
                        if len(options) > 1:
                            pick_idx, pick_err, should_quit = choose_numbered_option(
                                stdin_fd=stdin_fd,
                                render_once_fn=render_once,
                                title="Select notes target",
                                options=options,
                                invalid_selection_msg="Error: Enter a valid number to select a task.",
                            )
                            if should_quit:
                                break
                            if pick_err:
                                status = format_status_text(pick_err)
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            if pick_idx is None:
                                status = ""
                                status_until = 0.0
                                continue
                            target_id = options[pick_idx][0]
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        if not clipboard_text.strip():
                            status = format_status_text("Error: Clipboard is empty.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        cmd = build_add_notes_command(script_dir, target_id, input_file)
                        cmd[-1] = clipboard_text
                        add_proc = subprocess.run(
                            cmd,
                            capture_output=True,
                            text=True,
                            cwd=script_dir,
                        )
                        if add_proc.returncode != 0:
                            msg = (add_proc.stderr or add_proc.stdout or "Add failed").strip()
                            status = format_status_text(f"Error: {msg}")
                            status_until = time.time() + STATUS_TTL_SECONDS
                        else:
                            status = ""
                            status_until = 0.0
                    except Exception as exc:
                        status = format_status_text(f"Error: Add failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"v" and "v" in base_allowed_actions:
                    show_notes = not show_notes
                if ch == b"d" and "d" in base_allowed_actions:
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        if not isinstance(selected_task, dict):
                            status = format_status_text("Error: Selected task is invalid.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        clipboard_proc = subprocess.run(
                            ["wl-paste"],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        clipboard_text = clipboard_proc.stdout
                        selected_id = str(selected_task.get("id") or "").strip()
                        if not selected_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        inserted_count = ingest_deadline_extension_subtasks(tasks, selected_id, clipboard_text)
                        if inserted_count > 0:
                            normalized_tasks = [normalize_task_shape(task) for task in tasks if isinstance(task, dict)]
                            in_path.write_text(
                                json.dumps(normalized_tasks, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8",
                            )
                            data = json.loads(in_path.read_text(encoding='utf-8'))
                            tasks = normalize_tasks(data)
                            selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                            if not isinstance(selected_task, dict):
                                status = format_status_text("Error: Selected task is invalid.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                        message = build_confirm_deadline_extension_status(selected_task, clipboard_text)
                        status = format_status_text(message)
                        status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Confirm deadline extension failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
                if ch == b"m":
                    try:
                        data = json.loads(in_path.read_text(encoding='utf-8'))
                        tasks = normalize_tasks(data)
                        selected_task = get_view_task(tasks, task_id=selected_id, program=args.program)
                        latest_id = str(selected_task.get("id") or "").strip() if isinstance(selected_task, dict) else ""
                        if not latest_id:
                            status = format_status_text("Error: No selected task id found.")
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        msg_options = build_message_target_options(selected_task, input_file=input_file)
                        if not msg_options:
                            continue
                        pick_idx, pick_err, should_quit = choose_numbered_option(
                            stdin_fd=stdin_fd,
                            render_once_fn=render_once,
                            title="Select message type",
                            options=msg_options,
                            invalid_selection_msg="Error: Enter a valid number to select a message.",
                        )
                        if should_quit:
                            break
                        if pick_err:
                            status = format_status_text(pick_err)
                            status_until = time.time() + STATUS_TTL_SECONDS
                            continue
                        if pick_idx is None:
                            status = ""
                            status_until = 0.0
                            continue
                        picked_kind = msg_options[pick_idx][0]
                        if picked_kind == "subs-deadline-extension":
                            msg_cmd = build_subs_deadline_extension_message_command(script_dir, str(in_path.resolve()), latest_id)
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(SUBS_DEADLINE_EXTENSION_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        elif picked_kind == "subs-initiation":
                            msg_cmd = build_subs_initiation_message_command(script_dir, str(in_path.resolve()), latest_id)
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(SUBS_INITIATION_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        elif picked_kind == "news-completion":
                            msg_cmd = build_news_completion_message_command(script_dir, str(in_path.resolve()), latest_id)
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(NEWS_COMPLETION_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        elif picked_kind == "posts-completion":
                            msg_cmd = build_posts_completion_message_command(script_dir, str(in_path.resolve()), latest_id)
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(POSTS_COMPLETION_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        elif picked_kind in {"subs-draft-submission", "subs-final-submission"}:
                            if picked_kind == "subs-draft-submission":
                                msg_cmd = build_subs_draft_submission_message_command(
                                    script_dir, str(in_path.resolve()), latest_id
                                )
                                copied_status = SUBS_DRAFT_SUBMISSION_MESSAGE_COPIED_STATUS
                            else:
                                msg_cmd = build_subs_final_submission_message_command(
                                    script_dir, str(in_path.resolve()), latest_id
                                )
                                copied_status = SUBS_FINAL_SUBMISSION_MESSAGE_COPIED_STATUS
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(copied_status)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        elif picked_kind == "task-assignment":
                            msg_cmd = build_task_assignment_message_command(script_dir, str(in_path.resolve()), latest_id)
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(SUBS_SUMMARY_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                        else:
                            clipboard_proc = subprocess.run(
                                ["wl-paste"],
                                capture_output=True,
                                text=True,
                                check=True,
                            )
                            next_assigner, next_task_name = parse_next_task_clipboard_payload(clipboard_proc.stdout)
                            if not next_task_name:
                                status = format_status_text("Error: Clipboard is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            msg_cmd = build_subs_completion_message_command(
                                script_dir,
                                str(in_path.resolve()),
                                latest_id,
                                next_task_name,
                                next_assigner,
                            )
                            msg_proc = subprocess.run(msg_cmd, capture_output=True, text=True)
                            if msg_proc.returncode != 0:
                                msg = (msg_proc.stderr or msg_proc.stdout or "Message generation failed").strip()
                                status = format_status_text(f"Error: {msg}")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            message_text = msg_proc.stdout.strip()
                            if not message_text:
                                status = format_status_text("Error: Generated message is empty.")
                                status_until = time.time() + STATUS_TTL_SECONDS
                                continue
                            copy_proc = subprocess.Popen(
                                ["wl-copy"],
                                stdin=subprocess.PIPE,
                                text=True,
                            )
                            if copy_proc.stdin:
                                copy_proc.stdin.write(message_text)
                                copy_proc.stdin.close()
                            status = format_status_text(SUBS_COMPLETION_MESSAGE_COPIED_STATUS)
                            status_until = time.time() + STATUS_TTL_SECONDS
                    except Exception as exc:
                        status = format_status_text(f"Error: Message failed: {exc}")
                        status_until = time.time() + STATUS_TTL_SECONDS
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_term)
        # Show cursor again before exit.
        sys.stdout.write('\x1b[?25h')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
