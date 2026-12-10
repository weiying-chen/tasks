import unittest
from datetime import datetime, timezone, timedelta

import create_message


class CreateMessageTests(unittest.TestCase):
    def test_single_episode_submission_messages_omit_clip_number(self):
        task = {"name": "大愛學漢醫(支氣管擴張症 中醫有解)"}
        self.assertEqual(
            create_message.format_subs_draft_submission_message(task),
            "翻譯好...\n『大愛學漢醫_支氣管擴張症 中醫有解』\n...謝謝~",
        )
        self.assertEqual(
            create_message.format_subs_final_submission_message(task),
            "附上...\n『大愛學漢醫_支氣管擴張症 中醫有解』\n...的定稿及相關圖片。謝謝~",
        )

    def test_deadline_window_keeps_baseline_and_shifts_extension_for_day_off(self):
        task = {
            "deadline": "2026-11-17T02:36:00Z",
            "stages": [{
                "deadline": "2026-11-17T02:36:00Z",
                "extensions": [{
                    "type": "news",
                    "name": "新聞",
                    "startAt": "2026-11-16T01:00:00Z",
                    "workMinutes": 383,
                }],
            }],
        }

        baseline, extended = create_message.deadline_window_local(task)
        self.assertEqual(create_message.format_message_date(baseline), "11/17（二）10:36")
        self.assertEqual(create_message.format_message_date(extended), "11/19（四）08:59")

    def test_news_completion_message_uses_latest_scheduled_news_extension(self):
        tasks = [{
            "id": "1",
            "stages": [{"extensions": [
                {"type": "news", "name": "尼受證馬健智", "scheduledDate": "2026-11-12"},
                {"type": "posts", "name": "今日貼文", "scheduledDate": "2026-11-13"},
                {"type": "news", "name": "加薩帳棚拉娜", "scheduledDate": "2026-11-13"},
            ]}],
        }]

        self.assertEqual(
            create_message.create_message(tasks, msg_type="news-completion"),
            "您好，11/13 加薩帳棚拉娜 英文配音稿及相關檔案已上傳，感恩~",
        )

    def test_posts_completion_message_lists_post_dates_and_mentions_assigner(self):
        tasks = [{
            "id": "108",
            "assigner": "Evelyn",
            "stages": [{"extensions": [
                {"type": "posts", "name": "薪火相傳度人間", "sourceText": "1. alex\\n11/17薪火相傳度人間"},
                {"type": "news", "name": "新聞", "scheduledDate": "2026-11-19"},
                {"type": "posts", "name": "承師慧命愛相連", "sourceText": "7. alex\\n11/21承師慧命愛相連"},
            ]}],
        }]

        self.assertEqual(
            create_message.create_message(tasks, msg_type="posts-completion"),
            "@Evelyn 好，附上11/17及11/21人間菩提小編文，謝謝~",
        )

    def test_format_mention_prefixes_names_once(self):
        self.assertEqual(create_message.format_mention("Evelyn"), "@Evelyn")
        self.assertEqual(create_message.format_mention("@Evelyn"), "@Evelyn")
        self.assertEqual(create_message.format_mention(""), "")

    def test_draft_submission_message_has_no_blank_lines(self):
        task = {"name": "人文講堂(心理投資學 - 張家齊) 3 個短版"}

        self.assertEqual(
            create_message.format_subs_draft_submission_message(task),
            "翻譯好...\n"
            "『人文講堂_心理投資學 - 張家齊 [1]』\n"
            "『人文講堂_心理投資學 - 張家齊 [2]』\n"
            "『人文講堂_心理投資學 - 張家齊 [3]』\n"
            "...謝謝~",
        )

    def test_final_submission_message_has_no_blank_lines(self):
        task = {"name": "人文講堂(心理投資學 - 張家齊) 3 個短版"}

        self.assertEqual(
            create_message.format_subs_final_submission_message(task),
            "附上...\n"
            "『人文講堂_心理投資學 - 張家齊 [1]』\n"
            "『人文講堂_心理投資學 - 張家齊 [2]』\n"
            "『人文講堂_心理投資學 - 張家齊 [3]』\n"
            "...的定稿及相關圖片。謝謝~",
        )

    def test_deadline_window_local_uses_stored_extension_minutes(self):
        task = {
            "id": "1",
            "name": "Task",
            "assigner": "Evelyn",
            "stages": [
                {
                    "deadline": "2026-05-15T02:16:00Z",
                    "extensions": [
                        {"name": "英文新聞+錄音", "workMinutes": 120},
                    ],
                }
            ],
        }
        previous, next_deadline = create_message.deadline_window_local(task)
        self.assertEqual(create_message.format_message_date(previous), "5/15（五）10:16")
        self.assertEqual(create_message.format_message_date(next_deadline), "5/15（五）13:16")

    def test_deadline_window_local_falls_back_to_computed_deadline(self):
        task = {
            "id": "11",
            "name": "Task",
            "startAt": "2026-05-26T07:04:00Z",
            "workMinutes": 576,
        }
        previous, next_deadline = create_message.deadline_window_local(task, extension_minutes=0)
        self.assertEqual(create_message.format_message_date(previous), "5/27（三）16:40")
        self.assertEqual(create_message.format_message_date(next_deadline), "5/27（三）16:40")

    def test_deadline_extension_message_defaults_to_latest_task(self):
        tasks = [
            {
                "id": "1",
                "name": "Old task",
                "startAt": "2026-05-01T00:00:00Z",
                "deadline": "2026-05-02T00:00:00Z",
                "workMinutes": 60,
            },
            {
                "id": "2",
                "name": "人文講堂 (個人品牌的密碼 - 丁菱娟) 4 個短版",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "startAt": "2026-05-13T00:40:00Z",
                        "deadline": "2026-05-15T02:16:00Z",
                        "workMinutes": 1056,
                        "extensions": [
                            {"type": "news", "name": "任意名稱A", "workMinutes": 130},
                            {"type": "posts", "name": "任意名稱B", "workMinutes": 60},
                        ],
                    }
                ],
            },
        ]

        message = create_message.create_message(tasks, msg_type="subs-deadline-extension")
        self.assertEqual(
            message,
            "今日做其他事時間是 3時10分\n\n"
            "英文新聞+錄音 2時10分\n"
            "小編文 1時\n\n"
            "人文講堂 (個人品牌的密碼 - 丁菱娟) 4 個短版，deadline由5/15（五）10:16，延後至5/15（五）14:26，請@Evelyn幫我確認，謝謝~",
        )

    def test_deadline_extension_message_does_not_ask_self_to_confirm(self):
        task = {
            "name": "3集大愛醫生館",
            "assigner": "Alex Chen",
            "stages": [
                {
                    "deadline": "2026-08-05T03:51:00Z",
                    "extensions": [
                        {"type": "news", "name": "其他工作", "workMinutes": 280},
                    ],
                }
            ],
        }

        message = create_message.format_subs_deadline_extension_message(task)

        self.assertNotIn("請@Alex Chen幫我確認", message)
        self.assertTrue(message.endswith("延後至8/6（四）08:31，謝謝~"), message)

    def test_deadline_extension_requires_subtasks(self):
        tasks = [
            {
                "id": "1",
                "name": "Only task",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "startAt": "2026-05-13T00:40:00Z",
                        "deadline": "2026-05-15T02:16:00Z",
                        "workMinutes": 1056,
                    }
                ],
            }
        ]

        with self.assertRaises(ValueError):
            create_message.create_message(tasks, msg_type="subs-deadline-extension")

    def test_deadline_extension_message_uses_stored_extension_minutes(self):
        tasks = [
            {
                "id": "1",
                "name": "Task",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "startAt": "2026-05-13T00:40:00Z",
                        "deadline": "2026-05-15T02:16:00Z",
                        "workMinutes": 1056,
                        "extensions": [
                            {"type": "news", "name": "任意名稱", "workMinutes": 120},
                        ],
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="subs-deadline-extension")
        self.assertIn("今日做其他事時間是 2時", message)

    def test_deadline_extension_falls_back_to_name_when_type_missing(self):
        tasks = [
            {
                "id": "1",
                "name": "Task",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "startAt": "2026-05-13T00:40:00Z",
                        "deadline": "2026-05-15T02:16:00Z",
                        "workMinutes": 1056,
                        "extensions": [
                            {"name": "舊資料名稱", "workMinutes": 60},
                        ],
                    }
                ],
            }
        ]
        message = create_message.create_message(tasks, msg_type="subs-deadline-extension")
        self.assertIn("舊資料名稱 1時", message)

    def test_deadline_extension_includes_only_current_workday_extensions(self):
        tasks = [
            {
                "id": "1",
                "name": "Task",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "startAt": "2026-05-13T00:40:00Z",
                        "deadline": "2026-05-15T02:16:00Z",
                        "workMinutes": 1056,
                        "extensions": [
                            {
                                "type": "news",
                                "name": "old extension",
                                "startAt": "2026-05-25T02:00:00Z",
                                "workMinutes": 60,
                            },
                            {
                                "type": "posts",
                                "name": "today extension",
                                "startAt": "2026-05-26T01:00:00Z",
                                "workMinutes": 50,
                            },
                        ],
                    }
                ],
            }
        ]
        now_local = datetime(2026, 5, 26, 16, 0, tzinfo=timezone(timedelta(hours=8)))
        message = create_message.create_message(tasks, msg_type="subs-deadline-extension", now_local=now_local)
        self.assertIn("今日做其他事時間是 50分", message)
        self.assertIn("小編文 50分", message)
        self.assertNotIn("英文新聞+錄音", message)
        self.assertIn("deadline由5/15（五）11:16", message)
        self.assertIn("延後至5/15（五）13:06", message)

    def test_extension_daily_totals_use_start_date_not_scheduled_date(self):
        task = {
            "stages": [{
                "extensions": [{
                    "type": "news",
                    "name": "scheduled news",
                    "scheduledDate": "2026-11-13",
                    "startAt": "2026-11-12T02:00:00Z",
                    "workMinutes": 60,
                }],
            }],
        }
        scheduled_day = datetime(2026, 11, 13).date()
        start_day = datetime(2026, 11, 12).date()

        self.assertEqual(
            create_message.aggregate_extensions(task, only_local_date=scheduled_day),
            [],
        )
        self.assertEqual(
            create_message.total_extension_minutes(task, only_local_date=scheduled_day),
            0,
        )
        self.assertEqual(
            create_message.aggregate_extensions(task, only_local_date=start_day),
            [("英文新聞+錄音", 60)],
        )
        self.assertEqual(
            create_message.total_extension_minutes(task, only_local_date=start_day),
            60,
        )

    def test_deadline_extension_uses_prior_subtasks_as_baseline(self):
        tasks = [
            {
                "id": "1",
                "name": "Task",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "deadline": "2026-05-27T08:40:00Z",
                        "extensions": [
                            {
                                "type": "news",
                                "name": "yesterday extension",
                                "startAt": "2026-05-27T02:00:00Z",
                                "workMinutes": 130,
                            },
                            {
                                "type": "news",
                                "name": "today extension",
                                "startAt": "2026-05-28T01:00:00Z",
                                "workMinutes": 110,
                            },
                        ],
                    }
                ],
            }
        ]
        now_local = datetime(2026, 5, 28, 10, 0, tzinfo=timezone(timedelta(hours=8)))
        message = create_message.create_message(tasks, msg_type="subs-deadline-extension", now_local=now_local)
        self.assertIn("英文新聞+錄音 1時50分", message)
        self.assertIn("deadline由5/28（四）09:50", message)
        self.assertIn("延後至5/28（四）11:40", message)

    def test_next_task_message_uses_finished_task_and_next_name(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Evelyn",
                "stages": [
                    {
                        "deadline": "2026-05-14T02:00:00Z",
                        "extensions": [
                            {"name": "其他事", "workMinutes": 60},
                        ],
                    }
                ],
            }
        ]

        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="新的任務",
        )
        self.assertEqual(
            message,
            "已完成目前完成任務，我接下來要翻譯新的任務，再麻煩@Evelyn便時幫忙設deadline，"
            "從5/14（四）11:00起算，謝謝~",
        )

    def test_next_task_message_uses_explicit_next_assigner(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Evelyn",
                "deadline": "2026-05-14T02:00:00Z",
            }
        ]
        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="新的任務",
            next_assigner="Alex",
        )
        self.assertIn("再麻煩@Alex便時幫忙設deadline", message)

    def test_next_task_message_prefers_mapping_from_next_task_name(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Evelyn",
                "deadline": "2026-05-14T02:00:00Z",
            }
        ]
        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="人文講堂（測試）",
        )
        self.assertIn("再麻煩@Evelyn便時幫忙設deadline", message)

    def test_next_task_message_uses_mapping_over_finished_task_owner(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Syharn Shen",
                "deadline": "2026-05-14T02:00:00Z",
            }
        ]
        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="精舍日常（測試）",
        )
        self.assertIn("再麻煩@張牧軒 Shawn便時幫忙設deadline", message)

    def test_next_task_message_uses_mapping_for_spiritual_talk(self):
        tasks = [
            {
                "id": "1",
                "name": "3集日日有新知 (如何讓蘋果更耐旱＋現代人都驚嘆的2500年前宇宙觀＋少睡多讀成績好?)",
                "assigner": "Elijah Salie",
                "deadline": "2026-06-18T08:53:00Z",
            }
        ]
        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="心靈講座(在不確定中走出確定 - 童子賢) 4 個短版",
        )
        self.assertIn("再麻煩@Evelyn便時幫忙設deadline", message)

    def test_next_task_message_uses_mapping_for_citizens_story(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Evelyn",
                "deadline": "2026-05-14T02:00:00Z",
            }
        ]
        message = create_message.create_message(
            tasks,
            msg_type="subs-completion",
            task_id="1",
            next_task_name="慈濟的故事(臺北的第二個家 、感念臺北因緣 、講藥師經結緣 )",
        )
        self.assertIn("再麻煩@張牧軒 Shawn便時幫忙設deadline", message)

    def test_next_task_message_requires_task_id_and_next_name(self):
        tasks = [
            {
                "id": "1",
                "name": "目前完成任務",
                "assigner": "Evelyn",
                "deadline": "2026-05-14T02:00:00Z",
            }
        ]
        with self.assertRaises(ValueError):
            create_message.create_message(tasks, msg_type="subs-completion", next_task_name="新的任務")
        with self.assertRaises(ValueError):
            create_message.create_message(tasks, msg_type="subs-completion", task_id="1")

    def test_subs_summary_message_uses_parenthesized_episode_titles(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
                "type": "subs",
                "contentSeconds": 364,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "assignee": "Shawn",
                        "workMinutes": 364,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")
        self.assertEqual(
            message,
            "請@Shawn翻譯3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共6分04秒，預計翻譯6時04分，deadline等手上工作完成後再給，謝謝~",
        )

    def test_self_assignment_message_uses_first_person_stage_wording(self):
        expected_prefixes = {
            "translate": "我接下來要翻譯3集",
            "edit": "我接下來要edit + 定稿3集",
            "finalize": "我接下來要翻譯 + 定稿3集",
        }
        for stage_name, expected_prefix in expected_prefixes.items():
            with self.subTest(stage=stage_name):
                tasks = [
                    {
                        "id": "1",
                        "name": "3集大愛醫生館（甲 + 乙 + 丙）",
                        "type": "subs",
                        "contentSeconds": 300,
                        "stages": [
                            {
                                "name": stage_name,
                                "assignee": "Alex Chen",
                                "workMinutes": 240,
                            }
                        ],
                    }
                ]

                message = create_message.create_message(tasks, msg_type="task-assignment")

                self.assertTrue(message.startswith(expected_prefix), message)

    def test_self_owned_personal_task_infers_alex_as_assignee(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛真健康（甲 + 乙 + 丙）",
                "type": "subs",
                "contentSeconds": 650,
                "assigner": "Alex Chen",
                "stages": [{"workMinutes": 520}],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")

        self.assertEqual(
            message,
            "我接下來要翻譯3集大愛真健康（甲 + 乙 + 丙），片長共10分50秒，"
            "預計翻譯8時40分，deadline等手上工作完成後再給，謝謝~",
        )

    def test_subs_summary_message_uses_edit_wording_for_edit_stage(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
                "type": "subs",
                "contentSeconds": 333,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "stage": "translate",
                        "assignee": "Emily Ding",
                        "workMinutes": 333,
                    },
                    {
                        "stage": "edit",
                        "assignee": "Shawn",
                        "workMinutes": 166,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")
        self.assertEqual(
            message,
            "請@Shawn edit + 定稿3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共5分33秒，翻譯工時5時33分，預計製作2時46分，deadline等手上工作完成後再給，謝謝~",
        )

    def test_subs_summary_message_uses_translation_and_finalization_wording(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（聲帶增胖 + 膽結石肆虐胰臟 + 晦暗不明出血點）",
                "type": "subs",
                "contentSeconds": 303,
                "assigner": "Alex Chen",
                "stages": [
                    {
                        "name": "finalize",
                        "assignee": "Elijah Salie",
                        "workMinutes": 242,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")

        self.assertEqual(
            message,
            "請@Elijah Salie翻譯 + 定稿3集大愛醫生館（聲帶增胖 + 膽結石肆虐胰臟 + 晦暗不明出血點），"
            "片長共5分03秒，謝謝~",
        )

    def test_subs_summary_message_omits_estimate_and_deadline_for_elijah(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
                "type": "subs",
                "contentSeconds": 364,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "stage": "translate",
                        "assignee": "Emily Ding",
                        "workMinutes": 364,
                    },
                    {
                        "stage": "edit",
                        "assignee": "Elijah Salie",
                        "workMinutes": 182,
                    },
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")
        self.assertEqual(
            message,
            "請@Elijah Salie edit + 定稿3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共6分04秒，翻譯工時6時04分，謝謝~",
        )

    def test_subs_summary_message_normalizes_elijah_assignee_prefix(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
                "type": "subs",
                "contentSeconds": 364,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "stage": "translate",
                        "assignee": "Emily Ding",
                        "workMinutes": 364,
                    },
                    {
                        "stage": "edit",
                        "assignee": "方便時給 Elijah Salie",
                        "workMinutes": 182,
                    },
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="task-assignment")
        self.assertEqual(
            message,
            "請@Elijah Salie edit + 定稿3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共6分04秒，翻譯工時6時04分，謝謝~",
        )

    def test_subs_initiation_message_uses_translate_wording(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
                "type": "subs",
                "contentSeconds": 364,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "stage": "translate",
                        "assignee": "Shawn",
                        "startAt": "2026-06-09T03:35:00Z",
                        "deadline": "2026-06-10T01:40:00Z",
                        "workMinutes": 364,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="subs-initiation")
        self.assertEqual(
            message,
            "請@Shawn翻譯3集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共6分04秒，預計做6時04分，從6/9（二）11:35起算，deadline 6/10（三）09:40，謝謝~",
        )

    def test_self_initiation_message_uses_first_person_stage_wording(self):
        expected_prefixes = {
            "translate": "我接下來要翻譯3集",
            "edit": "我接下來要edit + 定稿3集",
            "finalize": "我接下來要翻譯 + 定稿3集",
        }
        for stage_name, expected_prefix in expected_prefixes.items():
            with self.subTest(stage=stage_name):
                tasks = [
                    {
                        "id": "1",
                        "name": "3集大愛醫生館（甲 + 乙 + 丙）",
                        "type": "subs",
                        "contentSeconds": 300,
                        "stages": [
                            {
                                "name": stage_name,
                                "assignee": "Alex Chen",
                                "startAt": "2026-08-04T06:44:00Z",
                                "deadline": "2026-08-05T03:51:00Z",
                                "workMinutes": 240,
                            }
                        ],
                    }
                ]

                message = create_message.create_message(tasks, msg_type="subs-initiation")

                self.assertTrue(message.startswith(expected_prefix), message)

    def test_self_owned_personal_initiation_infers_alex_as_assignee(self):
        tasks = [
            {
                "id": "64",
                "name": "3集大愛真健康（甲 + 乙 + 丙）",
                "type": "subs",
                "contentSeconds": 650,
                "assigner": "Alex Chen",
                "stages": [
                    {
                        "startAt": "2026-08-27T01:40:00Z",
                        "deadline": "2026-08-28T02:20:00Z",
                        "workMinutes": 520,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="subs-initiation", task_id="64")

        self.assertEqual(
            message,
            "我接下來要翻譯3集大愛真健康（甲 + 乙 + 丙），片長共10分50秒，"
            "預計做8時40分，從8/27（四）09:40起算，deadline 8/28（五）10:20，謝謝~",
        )

    def test_subs_initiation_message_uses_edit_wording(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館（杯弓蛇影 乳房腫瘤 + 鬼門關走一遭~冠心病 + 住輸尿管）",
                "type": "subs",
                "contentSeconds": 333,
                "assigner": "Alex Chen",
                "stages": [
                    {
                        "stage": "translate",
                        "assignee": "Alex Chen",
                        "workMinutes": 333,
                    },
                    {
                        "stage": "edit",
                        "assignee": "Shawn",
                        "startAt": "2026-06-02T05:32:00Z",
                        "deadline": "2026-06-02T08:18:00Z",
                        "workMinutes": 166,
                    }
                ],
            }
        ]

        message = create_message.create_message(tasks, msg_type="subs-initiation")
        self.assertEqual(
            message,
            "請@Shawn edit + 定稿3集大愛醫生館（杯弓蛇影 乳房腫瘤 + 鬼門關走一遭~冠心病 + 住輸尿管），"
            "片長共5分33秒，翻譯工時5時33分，預計製作2時46分，從6/2（二）13:32起算，deadline 6/2（二）16:18，謝謝~",
        )

    def test_subs_summary_message_requires_parenthesized_episode_titles(self):
        tasks = [
            {
                "id": "1",
                "name": "3集大愛醫生館",
                "type": "subs",
                "contentSeconds": 364,
                "assigner": "Emily Ding",
                "stages": [
                    {
                        "assignee": "Alex Chen",
                        "workMinutes": 364,
                    }
                ],
            }
        ]

        with self.assertRaises(ValueError):
            create_message.create_message(tasks, msg_type="task-assignment")


if __name__ == "__main__":
    unittest.main()
