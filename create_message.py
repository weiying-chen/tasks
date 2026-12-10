#!/usr/bin/env python3
import argparse
import json
import re
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

from task_deadline import require_task_deadline_local, task_deadline_local
from task_stages import (
    get_task_assignee,
    get_task_content_seconds,
    get_previous_stage_work_minutes,
    get_task_stage,
    get_task_start_at,
    get_task_type,
    get_task_work_minutes,
)
from text_to_json import resolve_subs_assigner
from work_time import add_work_minutes, shift_deadline_to_workday

TZ_TAIPEI = timezone(timedelta(hours=8))
WEEKDAY_CN = ["一", "二", "三", "四", "五", "六", "日"]
TYPE_LABELS = {
    "news": "英文新聞+錄音",
    "posts": "小編文",
}
NO_DEADLINE_REQUEST_ASSIGNEES = {
    "Elijah Salie",
}
NO_WORK_ESTIMATE_ASSIGNEES = {
    "Elijah Salie",
}
SELF_ASSIGNEE = "Alex Chen"


def to_local(iso_str: str) -> datetime:
    return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(TZ_TAIPEI)


def format_message_date(d: datetime) -> str:
    return f"{d.month}/{d.day}（{WEEKDAY_CN[d.weekday()]}）{d.strftime('%H:%M')}"


def format_duration_for_message(total_minutes: int) -> str:
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours > 0 and minutes > 0:
        return f"{hours}時{minutes}分"
    if hours > 0:
        return f"{hours}時"
    return f"{minutes}分"


def format_duration_for_summary_message(total_minutes: int) -> str:
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours > 0 and minutes > 0:
        return f"{hours}時{minutes:02d}分"
    if hours > 0:
        return f"{hours}時"
    return f"{minutes}分"


def format_content_duration_for_message(total_seconds: int) -> str:
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes}分{seconds:02d}秒"


def format_mention(name: str) -> str:
    value = str(name or "").strip()
    if not value:
        return ""
    if value.startswith("@"):
        return value
    return f"@{value}"


def normalize_person_name(name: str) -> str:
    normalized = re.sub(r"\s+", " ", str(name or "").strip().lstrip("@"))
    normalized = re.sub(r"^(?:方便時|便時)\s*(?:給|幫)\s*", "", normalized)
    return normalized.strip()


def should_include_task_assignment_deadline(assignee: str) -> bool:
    return normalize_person_name(assignee) not in NO_DEADLINE_REQUEST_ASSIGNEES


def should_include_task_assignment_work_estimate(assignee: str) -> bool:
    return normalize_person_name(assignee) not in NO_WORK_ESTIMATE_ASSIGNEES


def parse_message_datetime(md: str, hm: str, year: int) -> datetime:
    m = re.match(r"(\d{1,2})/(\d{1,2})", md)
    t = re.match(r"(\d{1,2}):(\d{2})", hm)
    if not m or not t:
        raise ValueError("invalid date/time")
    month, day = int(m.group(1)), int(m.group(2))
    hour, minute = int(t.group(1)), int(t.group(2))
    return datetime(year, month, day, hour, minute, tzinfo=TZ_TAIPEI)


def parse_deadline_transition_message(text: str, year: int | None = None) -> tuple[datetime | None, datetime]:
    target_year = year or datetime.now(TZ_TAIPEI).year
    old_match = re.search(
        r"deadline\s*(?:由|從)\s*(\d{1,2}/\d{1,2})\s*(?:[（(][^）)]*[）)])?\s*(\d{1,2}:\d{2})",
        text,
        flags=re.I,
    )
    new_match = re.search(
        r"(?:延後|提前)(?:至|為)\s*(\d{1,2}/\d{1,2})\s*(?:[（(][^）)]*[）)])?\s*(\d{1,2}:\d{2})",
        text,
        flags=re.I,
    )
    if not new_match:
        raise ValueError("Cannot parse deadline")
    old_deadline = None
    if old_match:
        old_deadline = parse_message_datetime(old_match.group(1), old_match.group(2), target_year)
    new_deadline = parse_message_datetime(new_match.group(1), new_match.group(2), target_year)
    return old_deadline, new_deadline


def normalize_tasks(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise ValueError("JSON must be an object or array of objects")


def iter_tasks(tasks: list[dict]):
    for task in tasks:
        if isinstance(task, dict):
            yield task


def find_task_by_id(tasks: list[dict], task_id: str) -> dict | None:
    for task in iter_tasks(tasks):
        if task.get("id") == task_id:
            return task
    return None


def get_target_task(tasks: list[dict], task_id: str | None) -> dict:
    if not tasks:
        raise ValueError("No tasks found in input.")
    if task_id:
        task = find_task_by_id(tasks, task_id)
        if not task:
            raise ValueError(f"Task id not found: {task_id}")
        return task
    latest = tasks[-1]
    if not isinstance(latest, dict):
        raise ValueError("Latest task is invalid.")
    return latest


def extension_work_date(item: dict) -> date | None:
    start_at = item.get("startAt")
    if isinstance(start_at, str):
        return to_local(start_at).date()
    return None


def aggregate_extensions(task: dict, only_local_date=None) -> list[tuple[str, int]]:
    stage_extensions = []
    stages = task.get("stages")
    if isinstance(stages, list) and stages:
        active_stage = stages[-1]
        if isinstance(active_stage, dict):
            raw_extensions = active_stage.get("extensions")
            if isinstance(raw_extensions, list):
                stage_extensions = [item for item in raw_extensions if isinstance(item, dict)]
    if stage_extensions:
        totals: dict[str, int] = {}
        ordered_labels: list[str] = []
        for item in stage_extensions:
            if only_local_date is not None:
                work_date = extension_work_date(item)
                if work_date is not None and work_date != only_local_date:
                    continue
            item_type = str(item.get("type") or "").strip().lower()
            label = TYPE_LABELS.get(item_type)
            if not label:
                label = str(item.get("name") or "").strip()
            minutes = item.get("workMinutes")
            if not label or not isinstance(minutes, int) or minutes <= 0:
                continue
            if label not in totals:
                ordered_labels.append(label)
                totals[label] = 0
            totals[label] += minutes
        return [(label, totals[label]) for label in ordered_labels]

    return []


def total_extension_minutes(task: dict, only_local_date=None) -> int:
    total = 0
    stages = task.get("stages")
    if isinstance(stages, list) and stages:
        active_stage = stages[-1]
        if isinstance(active_stage, dict):
            raw_extensions = active_stage.get("extensions")
            if isinstance(raw_extensions, list):
                for item in raw_extensions:
                    if not isinstance(item, dict):
                        continue
                    if only_local_date is not None:
                        work_date = extension_work_date(item)
                        if work_date is not None and work_date != only_local_date:
                            continue
                    minutes = item.get("workMinutes")
                    if isinstance(minutes, int) and minutes > 0:
                        total += minutes
                if total > 0 or raw_extensions:
                    return total
    return total


def format_subs_deadline_extension_message(task: dict, now_local: datetime | None = None) -> str:
    if now_local is None:
        now_local = datetime.now(TZ_TAIPEI)
    assignment = str(task.get("name") or "").strip()
    assigner = str(task.get("assigner") or "").strip()
    assignments = aggregate_extensions(task, only_local_date=now_local.date())
    today_minutes = sum(minutes for _, minutes in assignments)
    if today_minutes <= 0:
        raise ValueError("Task has no subtasks for current workday.")
    all_extension_minutes = total_extension_minutes(task)
    previous_minutes = max(all_extension_minutes - today_minutes, 0)
    base_deadline = require_task_deadline_local(task)
    effective_base_deadline = shift_deadline_to_workday(base_deadline)
    previous = add_work_minutes(effective_base_deadline, previous_minutes) if previous_minutes > 0 else base_deadline
    next_deadline = add_work_minutes(shift_deadline_to_workday(previous), today_minutes)
    transition_text = "延後至" if next_deadline >= previous else "提前至"

    lines = []
    if today_minutes > 0:
        lines.append(f"今日做其他事時間是 {format_duration_for_message(today_minutes)}")
        lines.append("")
        for name, minutes in assignments:
            lines.append(f"{name} {format_duration_for_message(minutes)}")
        lines.append("")

    prefix = f"{assignment}，" if assignment else ""
    assigner_text = (
        f"，請{format_mention(assigner)}幫我確認"
        if assigner and normalize_person_name(assigner) != SELF_ASSIGNEE
        else ""
    )
    lines.append(
        f"{prefix}deadline由{format_message_date(previous)}，"
        f"{transition_text}{format_message_date(next_deadline)}{assigner_text}，謝謝~"
    )
    return "\n".join(lines)


def deadline_window_local(task: dict, extension_minutes: int | None = None) -> tuple[datetime, datetime]:
    base_deadline = require_task_deadline_local(task)
    if extension_minutes is None:
        extension_minutes = sum(minutes for _, minutes in aggregate_extensions(task))
    if extension_minutes <= 0:
        return base_deadline, base_deadline
    effective_deadline = shift_deadline_to_workday(base_deadline)
    return base_deadline, add_work_minutes(effective_deadline, extension_minutes)


def final_deadline_local(task: dict) -> datetime:
    _, final_deadline = deadline_window_local(task)
    return final_deadline


def resolve_next_task_assigner(next_task_name: str, fallback_assigner: str | None = None) -> str:
    try:
        return resolve_subs_assigner(next_task_name)
    except ValueError:
        return str(fallback_assigner or "").strip()


def parse_task_assignment_task_name(task_name: str) -> tuple[str, str, list[str]]:
    match = re.match(
        r"^\s*(?P<count>\d+|[零一二三四五六七八九十百千兩]+)\s*集\s*"
        r"(?P<program>.+?)\s*[（(](?P<episodes>.+?)[）)]\s*$",
        task_name,
    )
    if not match:
        raise ValueError("Task name does not include parenthesized episode titles.")

    count = match.group("count").strip()
    program = match.group("program").strip()
    episodes_text = match.group("episodes").strip()
    episodes = [part.strip() for part in re.split(r"\s*[+＋]\s*", episodes_text) if part.strip()]
    if not program or not episodes:
        raise ValueError("Task name does not include parenthesized episode titles.")
    return count, program, episodes


def parse_subs_submission_task_name(task_name: str) -> tuple[str, int | None]:
    match = re.match(
        r"^\s*(?P<program>.+?)\s*[（(](?P<title>.+?)[）)]\s*"
        r"(?:(?P<count>\d+)\s*個\s*短版)?\s*$",
        str(task_name or ""),
    )
    if not match:
        raise ValueError("Task name does not match the subtitle submission naming pattern.")
    program = match.group("program").strip()
    title = match.group("title").strip()
    count_text = match.group("count")
    count = int(count_text) if count_text is not None else None
    if not program or not title or count == 0:
        raise ValueError("Task name is missing its programme, title, or clip count.")
    if count is None and (
        re.match(r"(?:\d+|[零一二三四五六七八九十百千兩]+)\s*集", program)
        or re.search(r"[+＋]", title)
    ):
        raise ValueError("Task name describes an episode batch.")
    return f"{program}_{title}", count


def subs_submission_filenames(task: dict) -> list[str]:
    task_name = str(task.get("name") or "").strip()
    if not task_name:
        raise ValueError("Task is missing its name.")
    base_name, count = parse_subs_submission_task_name(task_name)
    if count is None:
        return [f"『{base_name}』"]
    return [f"『{base_name} [{index}]』" for index in range(1, count + 1)]


def format_subs_draft_submission_message(task: dict) -> str:
    filenames = subs_submission_filenames(task)
    filename_list = "\n".join(filenames)
    return f"翻譯好...\n{filename_list}\n...謝謝~"


def format_subs_final_submission_message(task: dict) -> str:
    filenames = subs_submission_filenames(task)
    filename_list = "\n".join(filenames)
    return f"附上...\n{filename_list}\n...的定稿及相關圖片。謝謝~"


def task_assignment_action_text(task: dict) -> str:
    stage = str(get_task_stage(task) or "").strip().lower()
    if stage == "edit":
        return "edit + 定稿"
    if stage == "finalize":
        return "翻譯 + 定稿"
    return "翻譯"


def format_task_action_prefix(assignee: str, action_text: str) -> str:
    if assignee == SELF_ASSIGNEE:
        return f"我接下來要{action_text}"
    separator = " " if action_text.startswith("edit") else ""
    return f"請{format_mention(assignee)}{separator}{action_text}"


def is_self_owned_task(task: dict) -> bool:
    return normalize_person_name(task.get("assigner") or "") == SELF_ASSIGNEE


def task_assignment_assignee(task: dict) -> str:
    assignee = normalize_person_name(get_task_assignee(task) or "")
    if not assignee and is_self_owned_task(task):
        return SELF_ASSIGNEE
    return assignee


def format_task_assignment_message(task: dict) -> str:
    task_name = str(task.get("name") or "").strip()
    assignee = task_assignment_assignee(task)
    work_minutes = get_task_work_minutes(task)
    content_seconds = get_task_content_seconds(task)
    if not task_name or not assignee:
        raise ValueError("Missing required fields for task-assignment message.")
    if not isinstance(work_minutes, int) or work_minutes <= 0:
        raise ValueError("Missing required work minutes for task-assignment message.")
    if not isinstance(content_seconds, int) or content_seconds < 0:
        raise ValueError("Missing required content seconds for task-assignment message.")

    count_text, program_name, episodes = parse_task_assignment_task_name(task_name)
    stage = str(get_task_stage(task) or "").strip().lower()
    is_translation = stage != "edit"
    action_text = task_assignment_action_text(task)
    message_prefix = format_task_action_prefix(assignee, action_text)
    episode_text = " + ".join(episodes)
    message = (
        f"{message_prefix}{count_text}集{program_name}（{episode_text}），"
        f"片長共{format_content_duration_for_message(content_seconds)}，"
    )
    include_work_estimate = should_include_task_assignment_work_estimate(assignee)
    if is_translation and include_work_estimate:
        message += f"預計翻譯{format_duration_for_summary_message(work_minutes)}，"
    elif not is_translation:
        translate_minutes = get_previous_stage_work_minutes(task, "translate")
        if translate_minutes is None and isinstance(work_minutes, int) and work_minutes > 0:
            translate_minutes = work_minutes * 2
        if isinstance(translate_minutes, int) and translate_minutes > 0:
            message += f"翻譯工時{format_duration_for_summary_message(translate_minutes)}，"
        if include_work_estimate:
            message += f"預計製作{format_duration_for_summary_message(work_minutes)}，"
    if should_include_task_assignment_deadline(assignee):
        return message + "deadline等手上工作完成後再給，謝謝~"
    return message + "謝謝~"


def format_subs_initiation_message(task: dict) -> str:
    task_name = str(task.get("name") or "").strip()
    assignee = task_assignment_assignee(task)
    start_at = str(get_task_start_at(task) or "").strip()
    work_minutes = get_task_work_minutes(task)
    content_seconds = get_task_content_seconds(task)
    deadline_local = task_deadline_local(task)
    if not task_name or not assignee:
        raise ValueError("Missing required fields for subs-initiation message.")
    if not start_at:
        raise ValueError("Missing required startAt for subs-initiation message.")
    if not isinstance(work_minutes, int) or work_minutes <= 0:
        raise ValueError("Missing required work minutes for subs-initiation message.")
    if not isinstance(content_seconds, int) or content_seconds < 0:
        raise ValueError("Missing required content seconds for subs-initiation message.")
    if deadline_local is None:
        raise ValueError("Missing required deadline for subs-initiation message.")

    count_text, program_name, episodes = parse_task_assignment_task_name(task_name)
    start_text = format_message_date(to_local(start_at))
    deadline_text = format_message_date(deadline_local)
    action_text = task_assignment_action_text(task)
    message_prefix = format_task_action_prefix(assignee, action_text)
    episode_text = " + ".join(episodes)
    message = (
        f"{message_prefix}{count_text}集{program_name}（{episode_text}），"
        f"片長共{format_content_duration_for_message(content_seconds)}，"
    )
    if action_text == "翻譯":
        message += f"預計做{format_duration_for_summary_message(work_minutes)}，"
    else:
        if action_text == "edit + 定稿":
            translate_minutes = get_previous_stage_work_minutes(task, "translate")
            if translate_minutes is None:
                translate_minutes = work_minutes * 2
            message += f"翻譯工時{format_duration_for_summary_message(translate_minutes)}，"
        message += f"預計製作{format_duration_for_summary_message(work_minutes)}，"
    return message + f"從{start_text}起算，deadline {deadline_text}，謝謝~"


def format_subs_completion_message(finished_task: dict, next_task_name: str, next_assigner: str | None = None) -> str:
    completed_task = str(finished_task.get("name") or "").strip()
    fallback_assigner = str(finished_task.get("assigner") or "").strip()
    assigner = str(next_assigner or "").strip() or resolve_next_task_assigner(next_task_name, fallback_assigner)
    if not completed_task or not next_task_name or not assigner:
        raise ValueError("Missing required fields for subs-completion message.")

    start = final_deadline_local(finished_task)
    return (
        f"已完成{completed_task}，我接下來要翻譯{next_task_name}，"
        f"再麻煩{format_mention(assigner)}便時幫忙設deadline，"
        f"從{format_message_date(start)}起算，謝謝~"
    )


def format_news_completion_message(task: dict) -> str:
    stages = task.get("stages")
    active_stage = stages[-1] if isinstance(stages, list) and stages else {}
    extensions = active_stage.get("extensions") if isinstance(active_stage, dict) else None
    latest_news = next(
        (
            item for item in reversed(extensions or [])
            if isinstance(item, dict) and str(item.get("type") or "").strip().lower() == "news"
        ),
        None,
    )
    if latest_news is None:
        raise ValueError("Task has no news extension.")
    name = str(latest_news.get("name") or "").strip()
    scheduled_date = str(latest_news.get("scheduledDate") or "").strip()
    if not name or not scheduled_date:
        raise ValueError("Latest news extension is missing its name or scheduledDate.")
    try:
        news_date = date.fromisoformat(scheduled_date)
    except ValueError as exc:
        raise ValueError("Latest news extension has an invalid scheduledDate.") from exc
    return f"您好，{news_date.month}/{news_date.day} {name} 英文配音稿及相關檔案已上傳，感恩~"


def post_extension_date_text(extension: dict) -> str:
    scheduled_date = str(extension.get("scheduledDate") or "").strip()
    if scheduled_date:
        try:
            post_date = date.fromisoformat(scheduled_date)
        except ValueError as exc:
            raise ValueError("Post extension has an invalid scheduledDate.") from exc
        return f"{post_date.month}/{post_date.day}"

    source_text = str(extension.get("sourceText") or "")
    match = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", source_text)
    if not match:
        raise ValueError("Post extension is missing its publication date.")
    month, day = (int(part) for part in match.groups())
    try:
        date(2000, month, day)
    except ValueError as exc:
        raise ValueError("Post extension has an invalid publication date.") from exc
    return f"{month}/{day}"


def format_posts_completion_message(task: dict) -> str:
    stages = task.get("stages")
    active_stage = stages[-1] if isinstance(stages, list) and stages else {}
    extensions = active_stage.get("extensions") if isinstance(active_stage, dict) else None
    posts = [
        item for item in (extensions or [])
        if isinstance(item, dict) and str(item.get("type") or "").strip().lower() == "posts"
    ]
    assigner = str(task.get("assigner") or "").strip()
    if not posts or not assigner:
        raise ValueError("Task is missing post extensions or an assigner.")

    dates = list(dict.fromkeys(post_extension_date_text(post) for post in posts))
    if len(dates) == 1:
        date_text = dates[0]
    elif len(dates) == 2:
        date_text = "及".join(dates)
    else:
        date_text = f"{'、'.join(dates[:-1])}及{dates[-1]}"
    return f"{format_mention(assigner)} 好，附上{date_text}人間菩提小編文，謝謝~"


def create_message(
    tasks: list[dict],
    msg_type: str,
    task_id: str | None = None,
    next_task_name: str | None = None,
    next_assigner: str | None = None,
    now_local: datetime | None = None,
) -> str:
    if msg_type == "subs-deadline-extension":
        task = get_target_task(tasks, task_id)
        return format_subs_deadline_extension_message(task, now_local=now_local)
    if msg_type == "subs-completion":
        if not task_id:
            raise ValueError("--task-id is required for subs-completion message.")
        name = str(next_task_name or "").strip()
        if not name:
            raise ValueError("--next-task-name is required for subs-completion message.")
        finished_task = get_target_task(tasks, task_id)
        assigner = str(next_assigner or "").strip() or None
        return format_subs_completion_message(finished_task, name, assigner)
    if msg_type == "news-completion":
        task = get_target_task(tasks, task_id)
        return format_news_completion_message(task)
    if msg_type == "posts-completion":
        task = get_target_task(tasks, task_id)
        return format_posts_completion_message(task)
    if msg_type == "subs-draft-submission":
        task = get_target_task(tasks, task_id)
        return format_subs_draft_submission_message(task)
    if msg_type == "subs-final-submission":
        task = get_target_task(tasks, task_id)
        return format_subs_final_submission_message(task)
    if msg_type == "task-assignment":
        task = get_target_task(tasks, task_id)
        return format_task_assignment_message(task)
    if msg_type == "subs-initiation":
        task = get_target_task(tasks, task_id)
        return format_subs_initiation_message(task)
    raise ValueError(f"Unsupported message type: {msg_type}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", "--infile", default="tasks.json", help="input JSON path")
    parser.add_argument("--type", required=True, help="message type, e.g. subs-deadline-extension")
    parser.add_argument("--task-id", help="specific task id; default is latest top-level task")
    parser.add_argument("--next-task-name", help="next task name for subs-completion message")
    parser.add_argument("--next-assigner", help="assigner for the subs-completion message")
    args = parser.parse_args()

    in_path = Path(args.infile)
    data = json.loads(in_path.read_text(encoding="utf-8"))
    tasks = normalize_tasks(data)
    try:
        message = create_message(
            tasks,
            msg_type=args.type,
            task_id=args.task_id,
            next_task_name=args.next_task_name,
            next_assigner=args.next_assigner,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(message)


if __name__ == "__main__":
    main()
