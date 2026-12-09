import unittest
from datetime import datetime, timezone, timedelta
from unittest import mock
import re

import view_latest_task


class LatestTaskActionsTests(unittest.TestCase):
    def test_add_notes_shortcut_is_disabled(self):
        for mode in ("personal", "coworker", "all"):
            with self.subTest(mode=mode):
                self.assertNotIn("N", view_latest_task.allowed_actions_for_mode(mode))

    def test_navigation_actions_appear_before_quit(self):
        line = view_latest_task.build_actions_line(can_go_previous=True, can_go_next=True)
        self.assertTrue(self.strip_ansi(line).endswith("go to previous task | go to next task | quit"))

    def test_task_navigation_follows_list_order_and_stops_at_edges(self):
        tasks = [{"id": key, "name": name} for key, name in (
            ("9", "人文講堂(甲)"), ("2", "心靈講座(乙)"), ("7", "人文講堂(丙)"),
        )]
        neighbors = view_latest_task.task_neighbors
        self.assertEqual(neighbors(tasks, tasks[-1]), ("2", None))
        self.assertEqual(neighbors(tasks, tasks[1]), ("9", "7"))
        self.assertEqual(neighbors(tasks, tasks[0]), (None, "2"))
        self.assertEqual(neighbors(tasks, tasks[-1], "人文講堂"), ("9", None))

    @mock.patch("view_latest_task.subprocess.run")
    def test_copy_to_clipboard_waits_for_success(self, run_mock):
        view_latest_task.copy_to_clipboard("copied text")

        run_mock.assert_called_once_with(
            ["wl-copy"], input="copied text", text=True, check=True
        )

    def test_action_debounce_rejects_rapid_repeat(self):
        self.assertTrue(view_latest_task.should_accept_action(b"e", None, 10.0))
        self.assertFalse(view_latest_task.should_accept_action(b"e", (b"e", 10.0), 10.1))
        self.assertTrue(view_latest_task.should_accept_action(b"e", (b"e", 10.0), 10.6))

    def strip_ansi(self, text: str) -> str:
        return re.sub(r"\x1b\[[0-9;]*m", "", text)

    def test_copy_success_status_messages(self):
        self.assertEqual(
            view_latest_task.SUBS_DEADLINE_EXTENSION_MESSAGE_COPIED_STATUS,
            "Success: Subs deadline extension message copied to clipboard",
        )
        self.assertEqual(
            view_latest_task.SUBS_COMPLETION_MESSAGE_COPIED_STATUS,
            "Success: Subs completion message copied to clipboard",
        )
        self.assertEqual(
            view_latest_task.SUBS_INITIATION_MESSAGE_COPIED_STATUS,
            "Success: Subs initiation message copied to clipboard",
        )
        self.assertEqual(
            view_latest_task.NEWS_COMPLETION_MESSAGE_COPIED_STATUS,
            "Success: News completion message copied to clipboard",
        )
        self.assertEqual(
            view_latest_task.POSTS_COMPLETION_MESSAGE_COPIED_STATUS,
            "Success: Posts completion message copied to clipboard",
        )

    def test_format_status_text_uses_label_colors(self):
        self.assertEqual(view_latest_task.format_status_text("Success: Done"), "\x1b[32mSuccess: Done\x1b[0m")
        self.assertEqual(view_latest_task.format_status_text("Warning: Check"), "\x1b[33mWarning: Check\x1b[0m")
        self.assertEqual(view_latest_task.format_status_text("Error: Failed"), "\x1b[31mError: Failed\x1b[0m")

    def test_build_status_text_adds_label_and_color(self):
        self.assertEqual(
            view_latest_task.build_status_text("Error", "No task found"),
            "\x1b[31mError: No task found\x1b[0m",
        )

    def test_find_latest_task_id(self):
        tasks = [
            {"id": "1", "name": "A"},
            {"id": "7", "name": "B"},
        ]
        self.assertEqual(view_latest_task.find_latest_task_id(tasks), "7")

    def test_get_view_task_filters_latest_by_program(self):
        tasks = [
            {"id": "1", "name": "3集大愛真健康（A + B + C）"},
            {"id": "2", "name": "3集大愛醫生館（D + E + F）"},
            {"id": "3", "name": "2集大愛真健康（G + H）"},
        ]
        selected = view_latest_task.get_view_task(tasks, program="大愛真健康")
        self.assertEqual(selected["id"], "3")

    def test_get_view_task_id_overrides_program_filter(self):
        tasks = [
            {"id": "1", "name": "3集大愛真健康（A + B + C）"},
            {"id": "2", "name": "3集大愛醫生館（D + E + F）"},
        ]
        selected = view_latest_task.get_view_task(tasks, task_id="2", program="大愛真健康")
        self.assertEqual(selected["id"], "2")

    def test_build_add_to_latest_command(self):
        cmd = view_latest_task.build_add_to_latest_command("/tmp", "9", "extensions", "/tmp/tasks_coworkers.json")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/text_to_json.py",
                "--infile",
                "/tmp/tasks_coworkers.json",
                "--parent-id",
                "9",
                "--target",
                "extensions",
                "__CLIPBOARD__",
            ],
        )

    def test_build_add_notes_to_latest_command(self):
        cmd = view_latest_task.build_add_to_latest_command("/tmp", "9", "notes", "/tmp/tasks_coworkers.json")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/text_to_json.py",
                "--infile",
                "/tmp/tasks_coworkers.json",
                "--parent-id",
                "9",
                "--target",
                "notes",
                "__CLIPBOARD__",
            ],
        )

    def test_build_add_task_command(self):
        cmd = view_latest_task.build_add_task_command("/tmp", "/tmp/tasks_coworkers.json")
        self.assertEqual(cmd, ["/tmp/add_task.sh", "--file", "/tmp/tasks_coworkers.json"])

    def test_build_add_notes_command(self):
        cmd = view_latest_task.build_add_notes_command("/tmp", "9", "/tmp/tasks_coworkers.json")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/text_to_json.py",
                "--infile",
                "/tmp/tasks_coworkers.json",
                "--parent-id",
                "9",
                "--target",
                "notes",
                "__CLIPBOARD__",
            ],
        )

    def test_build_assign_coworker_command(self):
        cmd = view_latest_task.build_assign_coworker_command("/tmp", "/tmp/tasks_coworkers.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/assign_task.py",
                "--infile",
                "/tmp/tasks_coworkers.json",
                "--task-id",
                "9",
                "__CLIPBOARD__",
            ],
        )

    def test_build_confirm_task_start_command(self):
        cmd = view_latest_task.build_confirm_task_start_command("/tmp", "/tmp/tasks_coworkers.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/assign_task.py",
                "--mode",
                "task-start",
                "--infile",
                "/tmp/tasks_coworkers.json",
                "--task-id",
                "9",
                "__CLIPBOARD__",
            ],
        )

    def test_build_actions_line_for_coworker_mode_includes_confirm_task_start(self):
        line = self.strip_ansi(view_latest_task.build_actions_line(input_file="/tmp/tasks_coworkers.json"))
        self.assertIn("create task", line)
        self.assertIn("set start time", line)
        self.assertIn("t", view_latest_task.allowed_actions_for_mode("coworker"))

    def test_build_actions_line_for_personal_mode_uses_e_for_extensions(self):
        selected = {
            "id": "64",
            "name": "3集大愛真健康（甲 + 乙 + 丙）",
            "type": "subs",
            "stages": [{"assignee": "Alex Chen", "workMinutes": 520}],
        }
        line = self.strip_ansi(
            view_latest_task.build_actions_line(input_file="/tmp/tasks.json", selected_task=selected)
        )
        self.assertIn("add extensions", line)
        self.assertIn("handoff", line)
        self.assertIn("e", view_latest_task.allowed_actions_for_mode("personal"))
        self.assertNotIn("s", view_latest_task.allowed_actions_for_mode("personal"))

    def test_personal_non_subs_task_hides_handoff_action(self):
        selected = {"id": "65", "name": "Meeting", "type": "custom"}
        line = self.strip_ansi(
            view_latest_task.build_actions_line(input_file="/tmp/tasks.json", selected_task=selected)
        )
        self.assertNotIn("handoff", line)

    def test_personal_subs_task_hides_handoff_for_other_assignee(self):
        selected = {
            "id": "65",
            "name": "3集大愛醫生館（A + B + C）",
            "type": "subs",
            "assigner": "Alex Chen",
            "stages": [{"assignee": "Elijah Salie", "workMinutes": 300}],
        }
        line = self.strip_ansi(
            view_latest_task.build_actions_line(input_file="/tmp/tasks.json", selected_task=selected)
        )
        self.assertNotIn("handoff", line)

    def test_legacy_self_assigned_subs_task_can_handoff_without_stage_assignee(self):
        selected = {
            "id": "66",
            "name": "3集大愛醫生館（A + B + C）",
            "type": "subs",
            "assigner": "Alex Chen",
            "stages": [{"workMinutes": 300}],
        }
        line = self.strip_ansi(
            view_latest_task.build_actions_line(input_file="/tmp/tasks.json", selected_task=selected)
        )
        self.assertIn("handoff", line)

    def test_build_handoff_command(self):
        self.assertEqual(
            view_latest_task.build_handoff_command(
                "/tmp",
                "/tmp/tasks.json",
                "/tmp/tasks_coworkers.json",
                "64",
            ),
            [
                "python3",
                "/tmp/handoff_task.py",
                "--source",
                "/tmp/tasks.json",
                "--target",
                "/tmp/tasks_coworkers.json",
                "--task-id",
                "64",
                "--print-id",
                "__CLIPBOARD__",
            ],
        )

    def test_build_actions_line_offers_latest_news_deadline_action(self):
        selected = {
            "id": "64",
            "name": "Task",
            "type": "subs",
            "stages": [{"extensions": [{"type": "news", "name": "Latest news"}]}],
        }
        line = self.strip_ansi(
            view_latest_task.build_actions_line(input_file="/tmp/tasks.json", selected_task=selected)
        )
        self.assertIn("set news finish time", line)

    def test_setting_latest_news_finish_time_updates_deadline_and_work_minutes(self):
        task = {
            "id": "64",
            "name": "Task",
            "stages": [{"extensions": [
                {
                    "type": "news",
                    "name": "Earlier news",
                    "startAt": "2026-11-24T01:00:00Z",
                    "workMinutes": 30,
                },
                {"type": "posts", "name": "Post", "workMinutes": 50},
                {
                    "type": "news",
                    "name": "Latest news",
                    "startAt": "2026-11-24T03:27:00Z",
                    "workMinutes": 50,
                },
            ]}],
        }

        extension = view_latest_task.set_latest_news_finish_time(
            task,
            "14:30",
            now_local=datetime(2026, 11, 24, 14, 30, tzinfo=timezone(timedelta(hours=8))),
        )

        self.assertEqual(extension["name"], "Latest news")
        self.assertEqual(extension["workMinutes"], 123)
        self.assertEqual(extension["deadline"], "2026-11-24T06:30:00Z")
        self.assertNotIn("endAt", extension)

    def test_setting_latest_news_finish_time_defaults_to_now(self):
        task = {
            "id": "64",
            "name": "Task",
            "stages": [{"extensions": [{
                "type": "news",
                "name": "Latest news",
                "startAt": "2026-11-24T03:27:00Z",
                "workMinutes": 50,
            }]}],
        }
        now_local = datetime(2026, 11, 24, 14, 30, tzinfo=timezone(timedelta(hours=8)))

        extension = view_latest_task.set_latest_news_finish_time(task, now_local=now_local)

        self.assertEqual(extension["workMinutes"], 123)
        self.assertEqual(extension["deadline"], "2026-11-24T06:30:00Z")

    def test_build_actions_line_for_started_coworker_task_includes_copy_message(self):
        selected = {
            "id": "1",
            "name": "3集大愛醫生館（放進去打~輸尿管結石 + 腰椎連環「扁」 + 肺腺癌先禮後兵）",
            "stages": [
                {
                    "type": "subs",
                    "name": "translate",
                    "assignee": "Emily Ding",
                    "startAt": "2026-06-23T05:20:00Z",
                    "deadline": "2026-06-24T03:19:00Z",
                    "workMinutes": 418,
                }
            ],
        }
        line = self.strip_ansi(
            view_latest_task.build_actions_line(
                input_file="/tmp/tasks_coworkers.json",
                selected_task=selected,
            )
        )
        self.assertIn("copy message", line)

    def test_build_notes_target_options_parent_and_extensions(self):
        latest = {
            "id": "6",
            "name": "Parent",
            "stages": [{"extensions": [{"name": "Child A"}, {"name": "Child B"}]}],
        }
        options = view_latest_task.build_notes_target_options(latest)
        self.assertEqual(
            options,
            [
                ("6", "Parent"),
                ("6::extension::0", "Child A (extension)"),
                ("6::extension::1", "Child B (extension)"),
            ],
        )

    def test_build_message_target_options_for_personal_tasks_with_today_extensions(self):
        latest = {
            "id": "1",
            "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
            "assigner": "Emily Ding",
            "stages": [
                {
                    "type": "subs",
                    "deadline": "2026-07-13T01:45:00Z",
                    "assignee": "Alex Chen",
                    "workMinutes": 364,
                    "contentSeconds": 364,
                    "extensions": [
                        {
                            "name": "守護天使食堂",
                            "type": "news",
                            "scheduledDate": "2026-07-13",
                            "startAt": "2026-07-13T00:23:46.391254Z",
                            "workMinutes": 110,
                        }
                    ],
                }
            ],
        }
        self.assertEqual(
            view_latest_task.build_message_target_options(
                latest,
                input_file="/tmp/tasks.json",
                now_local=datetime(2026, 7, 13, 9, 0, tzinfo=timezone(timedelta(hours=8))),
            ),
            [
                ("subs-deadline-extension", "Subs deadline extension message"),
                ("subs-completion", "Subs completion message"),
                ("news-completion", "News completion message"),
            ],
        )

    def test_build_message_target_options_includes_posts_completion(self):
        latest = {
            "id": "108",
            "name": "人文講堂(心理投資學 - 張家齊) 4個短版",
            "assigner": "Evelyn",
            "stages": [{"extensions": [
                {"name": "薪火相傳度人間", "type": "posts", "sourceText": "11/17薪火相傳度人間"},
            ]}],
        }

        self.assertEqual(
            view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks.json"),
            [
                ("subs-completion", "Subs completion message"),
                ("posts-completion", "Posts completion message"),
            ],
        )

    def test_build_message_target_options_hides_deadline_extension_without_today_extensions(self):
        latest = {
            "id": "1",
            "name": "人文講堂 (從閱讀到行動 - 莊勝翔) 3個短版",
            "assigner": "Evelyn",
            "stages": [
                {
                    "type": "subs",
                    "deadline": "2026-07-13T01:45:00Z",
                    "workMinutes": 1110,
                }
            ],
        }
        self.assertEqual(
            view_latest_task.build_message_target_options(
                latest,
                input_file="/tmp/tasks.json",
                now_local=datetime(2026, 7, 13, 9, 0, tzinfo=timezone(timedelta(hours=8))),
            ),
            [
                ("subs-completion", "Subs completion message"),
                ("subs-draft-submission", "Subs draft submission message"),
                ("subs-final-submission", "Subs final submission message"),
            ],
        )

    def test_personal_self_owned_task_offers_assignment_message(self):
        latest = {
            "id": "63",
            "name": "3集大愛真健康（甲 + 乙 + 丙）",
            "assigner": "Alex Chen",
            "contentSeconds": 650,
            "stages": [{"workMinutes": 520}],
        }

        self.assertEqual(
            view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks.json"),
            [
                ("subs-completion", "Subs completion message"),
                ("task-assignment", "Task assignment message"),
            ],
        )

    def test_started_personal_self_owned_task_offers_initiation_message(self):
        latest = {
            "id": "64",
            "name": "3集大愛真健康（甲 + 乙 + 丙）",
            "assigner": "Alex Chen",
            "contentSeconds": 650,
            "stages": [
                {
                    "startAt": "2026-08-27T01:40:00Z",
                    "deadline": "2026-08-28T02:20:00Z",
                    "workMinutes": 520,
                }
            ],
        }

        options = view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks.json")

        self.assertIn(("subs-initiation", "Subs initiation message"), options)

    def test_news_completion_option_follows_all_subs_messages(self):
        latest = {
            "id": "65",
            "name": "3集大愛真健康（甲 + 乙 + 丙）",
            "assigner": "Alex Chen",
            "contentSeconds": 650,
            "stages": [{
                "startAt": "2026-08-27T01:40:00Z",
                "deadline": "2026-08-28T02:20:00Z",
                "workMinutes": 520,
                "extensions": [{
                    "type": "news",
                    "name": "新聞項目",
                    "scheduledDate": "2026-11-13",
                    "startAt": "2026-11-12T02:00:00Z",
                    "workMinutes": 60,
                }],
            }],
        }

        self.assertEqual(
            view_latest_task.build_message_target_options(
                latest,
                input_file="/tmp/tasks.json",
                now_local=datetime(2026, 11, 12, 10, 0, tzinfo=timezone(timedelta(hours=8))),
            ),
            [
                ("subs-deadline-extension", "Subs deadline extension message"),
                ("subs-completion", "Subs completion message"),
                ("task-assignment", "Task assignment message"),
                ("subs-initiation", "Subs initiation message"),
                ("news-completion", "News completion message"),
            ],
        )

    def test_build_message_target_options_for_coworker_tasks(self):
        latest = {
            "id": "1",
            "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
            "assigner": "Emily Ding",
            "stages": [
                {
                    "type": "subs",
                    "assignee": "Alex Chen",
                    "startAt": "2026-06-09T03:35:00Z",
                    "deadline": "2026-06-10T01:40:00Z",
                    "workMinutes": 364,
                    "contentSeconds": 364,
                }
            ],
        }
        self.assertEqual(
            view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks_coworkers.json"),
            [
                ("task-assignment", "Task assignment message"),
                ("subs-initiation", "Subs initiation message"),
            ],
        )

    def test_build_message_target_options_hides_task_assignment_when_unassigned_in_coworker_mode(self):
        latest = {
            "id": "1",
            "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
            "assigner": "Emily Ding",
            "stages": [
                {
                    "type": "subs",
                    "workMinutes": 364,
                    "contentSeconds": 364,
                }
            ],
        }
        self.assertEqual(
            view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks_coworkers.json"),
            [],
        )

    def test_build_message_target_options_hides_task_initiation_when_start_missing_in_coworker_mode(self):
        latest = {
            "id": "1",
            "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
            "assigner": "Emily Ding",
            "stages": [
                {
                    "type": "subs",
                    "startAt": "2026-06-09T03:35:00Z",
                    "workMinutes": 364,
                    "contentSeconds": 364,
                }
            ],
        }
        self.assertEqual(
            view_latest_task.build_message_target_options(latest, input_file="/tmp/tasks_coworkers.json"),
            [],
        )

    def test_build_task_assignment_message_command(self):
        cmd = view_latest_task.build_task_assignment_message_command("/tmp", "/tmp/tasks.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "task-assignment",
                "--task-id",
                "9",
            ],
        )

    def test_build_subs_initiation_message_command(self):
        cmd = view_latest_task.build_subs_initiation_message_command("/tmp", "/tmp/tasks.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "subs-initiation",
                "--task-id",
                "9",
            ],
        )

    @mock.patch("view_latest_task.copy_to_clipboard")
    @mock.patch("view_latest_task.subprocess.run")
    def test_assign_coworker_and_copy_message_returns_assignment_status(self, run_mock, copy_mock):
        run_mock.side_effect = [
            mock.Mock(returncode=0, stdout="Assigned coworker in tasks.json", stderr=""),
            mock.Mock(returncode=0, stdout="assignment message", stderr=""),
        ]
        status = view_latest_task.assign_coworker_and_copy_message(
            "/tmp",
            "/tmp/tasks_coworkers.json",
            "9",
            "clipboard text",
        )
        self.assertEqual(status, view_latest_task.SUBS_SUMMARY_MESSAGE_COPIED_STATUS)
        copy_mock.assert_called_once_with("assignment message")

    @mock.patch("view_latest_task.copy_to_clipboard")
    @mock.patch("view_latest_task.subprocess.run")
    def test_set_task_start_and_copy_message_returns_initiation_status(self, run_mock, copy_mock):
        run_mock.side_effect = [
            mock.Mock(returncode=0, stdout="Confirmed coworker task start in tasks.json", stderr=""),
            mock.Mock(returncode=0, stdout="task initiation message", stderr=""),
        ]
        status = view_latest_task.set_task_start_and_copy_message(
            "/tmp",
            "/tmp/tasks_coworkers.json",
            "9",
            "clipboard text",
        )
        self.assertEqual(status, view_latest_task.SUBS_INITIATION_MESSAGE_COPIED_STATUS)
        copy_mock.assert_called_once_with("task initiation message")

    @mock.patch("view_latest_task.copy_to_clipboard")
    @mock.patch("view_latest_task.subprocess.run")
    def test_handoff_and_copy_message_returns_handoff_status(self, run_mock, copy_mock):
        run_mock.side_effect = [
            mock.Mock(returncode=0, stdout="7\n", stderr=""),
            mock.Mock(returncode=0, stdout="edit assignment message", stderr=""),
        ]

        status = view_latest_task.handoff_and_copy_message(
            "/tmp",
            "/tmp/tasks.json",
            "/tmp/tasks_coworkers.json",
            "64",
            "Alex Chen 請 Elijah Salie edit+定稿任務，謝謝~",
        )

        self.assertEqual(status, view_latest_task.HANDOFF_MESSAGE_COPIED_STATUS)
        copy_mock.assert_called_once_with("edit assignment message")

    def test_stage_accessors_use_active_stage(self):
        task = {
            "name": "Parent",
            "stages": [
                {
                    "type": "translate",
                    "assignee": "Alex",
                    "startAt": "2026-06-02T05:40:00Z",
                    "deadline": "2026-06-03T03:40:00Z",
                    "workMinutes": 960,
                    "contentSeconds": 1200,
                }
            ],
        }
        self.assertEqual(view_latest_task.get_task_type(task), "translate")
        self.assertEqual(view_latest_task.get_task_work_minutes(task), 960)

    def test_build_subs_deadline_extension_message_command(self):
        cmd = view_latest_task.build_subs_deadline_extension_message_command("/tmp", "/tmp/tasks.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "subs-deadline-extension",
                "--task-id",
                "9",
            ],
        )

    def test_build_news_completion_message_command(self):
        cmd = view_latest_task.build_news_completion_message_command("/tmp", "/tmp/tasks.json", "9")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "news-completion",
                "--task-id",
                "9",
            ],
        )

    def test_build_posts_completion_message_command(self):
        self.assertEqual(
            view_latest_task.build_posts_completion_message_command("/tmp", "/tmp/tasks.json", "108"),
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "posts-completion",
                "--task-id",
                "108",
            ],
        )

    def test_build_subs_completion_message_command(self):
        cmd = view_latest_task.build_subs_completion_message_command("/tmp", "/tmp/tasks.json", "9", "new task", "Alex")
        self.assertEqual(
            cmd,
            [
                "python3",
                "/tmp/create_message.py",
                "-i",
                "/tmp/tasks.json",
                "--type",
                "subs-completion",
                "--task-id",
                "9",
                "--next-task-name",
                "new task",
                "--next-assigner",
                "Alex",
            ],
        )

    def test_build_confirm_deadline_extension_status_warns_on_mismatch(self):
        task = {
            "id": "1",
            "name": "三集大愛醫生館",
            "stages": [
                {
                    "type": "subs",
                    "deadline": "2026-06-10T01:40:00Z",
                    "workMinutes": 120,
                    "contentSeconds": 120,
                }
            ],
        }
        clipboard_text = (
            "因deadline 已至，我先加時間 做其他事時間是 2時\n\n"
            "新聞英文與配音 2時\n\n"
            "三集大愛醫生館 deadline 由 6/10（三）09:40，延後至6/10（三）11:15，再請 Alex Chen方便時幫我確認，謝謝。"
        )
        status = view_latest_task.build_confirm_deadline_extension_status(
            task,
            clipboard_text,
            now_local=datetime(2026, 6, 10, 10, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        self.assertEqual(
            status,
            "Warning: Coworker deadline differs (provided 6/10（三）11:15, computed 6/10（三）11:40).",
        )

    def test_build_confirm_deadline_extension_status_reports_success_on_match(self):
        task = {
            "id": "1",
            "name": "三集大愛醫生館",
            "stages": [
                {
                    "type": "subs",
                    "deadline": "2026-06-10T01:40:00Z",
                    "workMinutes": 120,
                    "contentSeconds": 120,
                }
            ],
        }
        clipboard_text = (
            "因deadline 已至，我先加時間 做其他事時間是 1時35分\n\n"
            "新聞英文與配音 1時35分\n\n"
            "三集大愛醫生館 deadline 由 6/10（三）09:40，延後至6/10（三）11:15，再請 Alex Chen方便時幫我確認，謝謝。"
        )
        status = view_latest_task.build_confirm_deadline_extension_status(
            task,
            clipboard_text,
            now_local=datetime(2026, 6, 10, 10, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        self.assertEqual(
            status,
            "Success: Confirm deadline extension checked (6/10（三）11:15).",
        )

    def test_confirm_deadline_extension_accepts_conversational_wording(self):
        task = {
            "id": "8",
            "name": "3集大愛醫生館",
            "stages": [
                {
                    "deadline": "2026-09-07T02:26:00Z",
                    "workMinutes": 272,
                }
            ],
        }
        clipboard_text = (
            "Alex Chen因deadline已至，我先加時間\n\n"
            "翻譯英語新聞 3小時38分\n\n"
            "翻譯3集大愛醫生館 deadline從 9/7（一）10:26延後為9/7 15:04，"
            "請Alex再幫我確認，謝謝。"
        )

        status = view_latest_task.build_confirm_deadline_extension_status(
            task,
            clipboard_text,
            now_local=datetime(2026, 9, 7, 10, 26, tzinfo=timezone(timedelta(hours=8))),
        )

        self.assertEqual(
            status,
            "Success: Confirm deadline extension checked (9/7（一）15:04).",
        )
        self.assertEqual(
            view_latest_task.extract_deadline_extension_subtasks(clipboard_text),
            [("翻譯英語新聞", 218)],
        )

    def test_extract_deadline_extension_subtasks(self):
        clipboard_text = (
            "因deadline 已至，我先加時間 做其他事時間是 1時35分\n\n"
            "新聞英文與配音 1時35分\n\n"
            "三集大愛醫生館 deadline 由 6/10（三）09:40，延後至6/10（三）11:15，再請 Alex Chen方便時幫我確認，謝謝。"
        )
        self.assertEqual(
            view_latest_task.extract_deadline_extension_subtasks(clipboard_text),
            [("新聞英文與配音", 95)],
        )

    def test_ingest_deadline_extension_subtasks_adds_stage_extensions(self):
        tasks = [
            {
                "id": "1",
                "name": "三集大愛醫生館",
                "stages": [
                    {
                        "type": "subs",
                        "deadline": "2026-06-10T01:40:00Z",
                        "workMinutes": 364,
                        "contentSeconds": 364,
                    }
                ],
            }
        ]
        clipboard_text = (
            "因deadline 已至，我先加時間 做其他事時間是 1時35分\n\n"
            "新聞英文與配音 1時35分\n\n"
            "三集大愛醫生館 deadline 由 6/10（三）09:40，延後至6/10（三）11:15，再請 Alex Chen方便時幫我確認，謝謝。"
        )
        inserted = view_latest_task.ingest_deadline_extension_subtasks(tasks, "1", clipboard_text)
        self.assertEqual(inserted, 1)
        self.assertEqual(
            tasks[0]["stages"][0]["extensions"],
            [
                {
                    "name": "新聞英文與配音",
                    "workMinutes": 95,
                }
            ],
        )

    def test_ingest_deadline_extension_subtasks_is_idempotent_for_same_message(self):
        tasks = [
            {
                "id": "1",
                "name": "三集大愛醫生館",
                "stages": [
                    {
                        "type": "subs",
                        "deadline": "2026-06-10T01:40:00Z",
                        "workMinutes": 364,
                        "contentSeconds": 364,
                        "extensions": [
                            {
                                "name": "新聞英文與配音",
                                "workMinutes": 95,
                            }
                        ],
                    }
                ],
            }
        ]
        clipboard_text = (
            "因deadline 已至，我先加時間 做其他事時間是 1時35分\n\n"
            "新聞英文與配音 1時35分\n\n"
            "三集大愛醫生館 deadline 由 6/10（三）09:40，延後至6/10（三）11:15，再請 Alex Chen方便時幫我確認，謝謝。"
        )
        inserted = view_latest_task.ingest_deadline_extension_subtasks(tasks, "1", clipboard_text)
        self.assertEqual(inserted, 0)
        self.assertEqual(len(tasks[0]["stages"][0]["extensions"]), 1)

    def test_parse_next_task_clipboard_payload_plain_name(self):
        task_name = "人文講堂(教你輕鬆完勝年節焦慮 - 吳姵瑩) 3個短版"
        assignee, name = view_latest_task.parse_next_task_clipboard_payload(task_name)
        self.assertIsNone(assignee)
        self.assertEqual(name, task_name)

    def test_parse_next_task_clipboard_payload_rejects_non_task_text(self):
        with self.assertRaisesRegex(ValueError, "recognizable subtitle task name"):
            view_latest_task.parse_next_task_clipboard_payload("謝謝~")

    def test_parse_next_task_clipboard_payload_extracts_name_from_subs_block(self):
        clipboard_text = """請
Alex Chen 翻譯人文講堂 (人文講堂 親密搶奪：人性與法律的修煉 - 李永然) 6 個短版, 長度21分, 預計翻譯16時48分, deadline等手上工作完成再給

親密搶奪：人性與法律的修煉 - 李永然20260110
https://www.youtube.com/watch?v=C3gAhSDUe78
"""
        assignee, name = view_latest_task.parse_next_task_clipboard_payload(clipboard_text)
        self.assertIsNone(assignee)
        self.assertEqual(name, "人文講堂 (人文講堂 親密搶奪：人性與法律的修煉 - 李永然) 6 個短版")

    def test_parse_next_task_clipboard_payload_uses_program_selection_title(self):
        clipboard_text = """請
Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝：

【大愛學漢醫】 排氣不停 中醫有解 - 20221201
https://www.youtube.com/watch?v=DonrkiEXESs
"""
        assignee, name = view_latest_task.parse_next_task_clipboard_payload(clipboard_text)
        self.assertIsNone(assignee)
        self.assertEqual(name, "大愛學漢醫 (排氣不停 中醫有解)")

    def test_parse_next_task_clipboard_payload_strips_program_selection_pipe_metadata(self):
        clipboard_text = """請
Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝：

【大愛學漢醫】 吃出肺活力 — 肺癌照護 | 莊佳穎 | 大愛學漢醫 | 20220823
https://www.youtube.com/watch?v=example
"""
        assignee, name = view_latest_task.parse_next_task_clipboard_payload(clipboard_text)
        self.assertIsNone(assignee)
        self.assertEqual(name, "大愛學漢醫 (吃出肺活力 — 肺癌照護)")

    def test_parse_next_task_clipboard_payload_strips_program_selection_prefix(self):
        assignee, name = view_latest_task.parse_next_task_clipboard_payload(
            "請 Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝："
        )
        self.assertIsNone(assignee)
        self.assertEqual(name, "大愛學漢醫")

    def test_parse_next_task_clipboard_payload_groups_pipe_episode_titles(self):
        clipboard_text = """請
Alex Chen 翻譯3集日日有新知:

細嚼慢嚥的方法｜日日有新知｜李毅｜20240625
我是泡芙人嗎？怎麼辦？｜日日有新知｜李毅｜ 20231108
100％純果汁和體重的關聯｜日日有新知｜李毅｜20240711

片長共有9分鐘，預計做7小時12分鐘，完成手上的工作再給deadline，感恩~
"""

        assignee, name = view_latest_task.parse_next_task_clipboard_payload(clipboard_text)

        self.assertIsNone(assignee)
        self.assertEqual(
            name,
            "3集日日有新知（細嚼慢嚥的方法 + 我是泡芙人嗎？怎麼辦？ + 100％純果汁和體重的關聯）",
        )

    def test_choose_numbered_option_esc_cancels(self):
        with mock.patch("view_latest_task.os.read", return_value=b"\x1b"):
            pick_idx, pick_err, should_quit = view_latest_task.choose_numbered_option(
                stdin_fd=0,
                render_once_fn=lambda status="": "",
                title="Pick",
                options=[("a", "A"), ("b", "B")],
                invalid_selection_msg="bad",
            )
        self.assertIsNone(pick_idx)
        self.assertIsNone(pick_err)
        self.assertFalse(should_quit)

    def test_choose_numbered_option_q_requests_quit(self):
        with mock.patch("view_latest_task.os.read", return_value=b"q"):
            pick_idx, pick_err, should_quit = view_latest_task.choose_numbered_option(
                stdin_fd=0,
                render_once_fn=lambda status="": "",
                title="Pick",
                options=[("a", "A"), ("b", "B")],
                invalid_selection_msg="bad",
            )
        self.assertIsNone(pick_idx)
        self.assertIsNone(pick_err)
        self.assertTrue(should_quit)


if __name__ == "__main__":
    unittest.main()
