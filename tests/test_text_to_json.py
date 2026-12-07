import unittest
from datetime import datetime, timedelta, timezone

from subs_assigners import SUBS_PROGRAM_ASSIGNERS
import text_to_json
from task_stages import get_task_content_seconds, get_task_type, get_task_work_minutes, normalize_stages


class TextToJsonTests(unittest.TestCase):
    def test_subs_start_can_end_with_comma_before_deadline(self):
        for comma in (",", "，"):
            with self.subTest(comma=comma):
                message = (
                    "請 Alex Chen 翻譯人文講堂(植物是人類的好朋友 - 鐘秀媚) 5個短版, "
                    "長度21分, 預計翻譯16時48分(2天48分), "
                    f"從12/2（三）16:44{comma} deadline 為12/7(一)8:32, 謝謝！"
                )
                task, = text_to_json.parse_source_text(message, [], 2026)
                stage = task["stages"][0]
                self.assertEqual(stage["startAt"], "2026-12-02T08:44:00Z")
                self.assertEqual(stage["deadline"], "2026-12-07T00:32:00Z")
                self.assertEqual(stage["workMinutes"], 1008)

    def test_personal_task_assignee_is_always_alex(self):
        task = {"stages": [{"name": "translate", "workMinutes": 120}]}

        text_to_json.apply_personal_task_assignee(task)

        self.assertEqual(task["stages"][0]["assignee"], "Alex Chen")

    def test_personal_first_person_task_defaults_assignee_to_alex(self):
        task = {"stages": [{"name": "translate", "workMinutes": 266}]}

        text_to_json.apply_personal_task_assignee(task)

        self.assertEqual(task["stages"][0]["assignee"], "Alex Chen")

    def test_personal_task_assignee_overrides_existing_stage_assignee(self):
        task = {"stages": [{"name": "translate", "assignee": "Elijah Salie"}]}

        text_to_json.apply_personal_task_assignee(task)

        self.assertEqual(task["stages"][0]["assignee"], "Alex Chen")

    def test_normalize_task_shape_preserves_origin_link(self):
        task = {
            "id": "7",
            "name": "Linked task",
            "origin": {"file": "tasks.json", "taskId": "64"},
        }

        normalized = text_to_json.normalize_task_shape(task)

        self.assertEqual(normalized["origin"], {"file": "tasks.json", "taskId": "64"})

    def test_start_iso_uses_displayed_minute_boundary(self):
        taipei = timezone(timedelta(hours=8))
        now = datetime(2026, 8, 17, 13, 26, 58, 851476, tzinfo=taipei)

        self.assertEqual(text_to_json.start_iso_now(now), "2026-08-17T05:26:00Z")

    def test_add_chongde_post_as_single_extension(self):
        source = (
            "2.\talex\n"
            "7/27崇德感恩傳善念\n"
            "https://www.daai.tv/master/life-wisdom/P90230333?more=true"
        )
        tasks = [{"id": "53", "name": "Main task", "stages": [{}]}]

        items = text_to_json.parse_source_text(source, tasks, 2026)
        text_to_json.apply_extension_work_rule(items[0])
        self.assertTrue(text_to_json.append_extensions_under_parent(tasks, "53", items))

        extensions = tasks[0]["stages"][0]["extensions"]
        self.assertEqual(len(extensions), 1)
        self.assertEqual(extensions[0]["name"], "崇德感恩傳善念")
        self.assertEqual(extensions[0]["workMinutes"], 40)

    def test_parse_posts_only_keeps_alex(self):
        text = (
            "1. evelyn\n"
            "4/24大愛醫療永流傳\n"
            "https://example.com/a\n\n"
            "2. alex\n"
            "4/26無私大愛結好緣\n"
            "https://example.com/b\n"
        )
        tasks = text_to_json.parse_posts_input(text, "alex")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "無私大愛結好緣")
        self.assertEqual(get_task_work_minutes(tasks[0]), 40)
        self.assertEqual(get_task_type(tasks[0]), "posts")
        self.assertNotIn("assigner", tasks[0])

    def test_parse_posts_accepts_scheduled_owner_line(self):
        text = (
            "2.\t7/22(三)發 alex\n"
            "Reducing Brain Age to Prevent Dementia (人文講堂 - 養腦 防失智 - 曾文毅 [2])\n"
            "https://www.youtube.com/watch?v=LA76bSzLVgE&t=280s\n\n"
            "搭配 7/22 World Brain Day 世界腦健康日\n"
        )
        tasks = text_to_json.parse_posts_input(text, "alex")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(
            tasks[0]["name"],
            "Reducing Brain Age to Prevent Dementia (人文講堂 - 養腦 防失智 - 曾文毅 [2])",
        )
        self.assertEqual(get_task_work_minutes(tasks[0]), 40)
        self.assertEqual(get_task_type(tasks[0]), "posts")

    def test_parse_news_only_keeps_alex_chen(self):
        text = (
            "5/13\n\n"
            "Emily Ding: 美YMCA發食物 1:55\n"
            "Alex Chen: 墨安寧牙義診 1:50\n"
        )
        tasks = text_to_json.parse_news_input(text, 2026, "Alex Chen")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "墨安寧牙義診")
        self.assertEqual(get_task_content_seconds(tasks[0]), 110 * 60)
        self.assertEqual(get_task_work_minutes(tasks[0]), 130)
        self.assertEqual(get_task_type(tasks[0]), "news")

    def test_news_schedule_dates_survive_when_added_as_extensions(self):
        text = (
            "11/10\n"
            "Elijah Salie: 尼受證釋迦心蓮 2:38\n\n"
            "11/11\n"
            "張牧軒 Shawn: 尼受證維偉 2:21\n\n"
            "11/12\n"
            "Alex Chen: 尼受證比蒂莎 2:42\n"
            "Alex Chen: 墨土石流關懷 1:47\n"
        )
        parsed = text_to_json.parse_news_input(text, 2026, "Alex Chen")
        self.assertEqual(
            [(task["name"], task["scheduledDate"]) for task in parsed],
            [
                ("尼受證比蒂莎", "2026-11-12"),
                ("墨土石流關懷", "2026-11-12"),
            ],
        )

        parents = [{"id": "1", "name": "Current task", "stages": [{}]}]
        self.assertTrue(text_to_json.append_extensions_under_parent(parents, "1", parsed))
        normalized = text_to_json.normalize_tasks_json(parents)
        extensions = normalized[0]["stages"][0]["extensions"]
        self.assertEqual(
            [extension["scheduledDate"] for extension in extensions],
            ["2026-11-12", "2026-11-12"],
        )

    def test_parse_news_accepts_no_space_before_duration(self):
        text = (
            "6/5\n\n"
            "Alex\u00a0Chen: 爾灣人文揚名1:45\n"
            "Emily\u00a0Ding: 鹿野苑首浴佛 1:18\n"
        )
        tasks = text_to_json.parse_news_input(text, 2026, "Alex Chen")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "爾灣人文揚名")
        self.assertEqual(get_task_content_seconds(tasks[0]), 105 * 60)
        self.assertEqual(get_task_work_minutes(tasks[0]), 125)
        self.assertEqual(get_task_type(tasks[0]), "news")

    def test_parse_news_accepts_fullwidth_colon(self):
        text = (
            "7/29\n\n"
            "Alex Chen：墨修女學校 4:16\n"
            "Elijah Salie：美盲人中心慶生 1:07\n"
        )
        tasks = text_to_json.parse_news_input(text, 2026, "Alex Chen")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "墨修女學校")

    def test_parse_news_accepts_missing_duration(self):
        text = (
            "早安，新聞分配如下，謝謝大家~\n\n"
            "9/22\n"
            "Alex Chen：尼洪災發放\n"
            "Elijah Salie：雪梨牙醫義診 2:08\n"
        )

        tasks = text_to_json.parse_news_input(text, 2026, "Alex Chen")

        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "尼洪災發放")
        self.assertEqual(get_task_type(tasks[0]), "news")
        self.assertNotIn("contentSeconds", tasks[0])
        self.assertNotIn("workMinutes", tasks[0]["stages"][0])

    def test_parse_news_accepts_trailing_parenthetical_note(self):
        text = (
            "6/19\n\n"
            "Alex Chen: 賴索托冬令 2:11 (請寫完小編文再開始做)\n"
        )
        tasks = text_to_json.parse_news_input(text, 2026, "Alex Chen")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["name"], "賴索托冬令")
        self.assertEqual(get_task_content_seconds(tasks[0]), 131 * 60)
        self.assertEqual(get_task_work_minutes(tasks[0]), 151)
        self.assertEqual(get_task_type(tasks[0]), "news")

    def test_parse_source_text_uses_posts_before_subs(self):
        text = (
            "4. alex\n"
            "4/26無私大愛結好緣\n"
            "https://www.daai.tv/master/life-wisdom/P90230241?more=true\n"
        )
        parsed = text_to_json.parse_source_text(text, [{"id": "1", "name": "root"}], 2026)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], "2")
        self.assertEqual(parsed[0]["name"], "無私大愛結好緣")

    def test_parse_source_text_subs_shape(self):
        text = (
            "請 Anyone 翻譯人文講堂(活出自己的第三人生 - 丁菱娟) 5 個短版, 長度23分, "
            "預計翻譯18時30分(2天2時30分)，從5/6（三）13:49起算，deadline為5/8(五) 16:19，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(task["id"], "1")
        self.assertEqual(task["assigner"], "Evelyn")
        self.assertEqual(get_task_content_seconds(task), 1380)
        self.assertEqual(get_task_type(task), "subs")

    def test_parse_subs_start_time_without_from_prefix(self):
        text = (
            "請 Anyone 翻譯人文講堂(他們不能被遺忘 - 侯雯琪) 5個短版, 長度22分, "
            "預計翻譯17時36分(2天1時36分), 8/28（五）11:44起算, "
            "deadline 為9/1(二)14:20, 謝謝！"
        )

        task = text_to_json.parse_source_text(text, [], 2026)[0]

        self.assertEqual(task["stages"][0]["startAt"], "2026-08-28T03:44:00Z")

    def test_subs_program_assigner_uses_mapping_only(self):
        text = (
            "請 Someone 翻譯3集精舍日常(淳師父09 如律如儀) 3 個短版, 長度7分, "
            "預計翻譯5時45分，從4/28（二）16:10起算，deadline為4/29(三) 10:00，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["assigner"], "張牧軒 Shawn")

    def test_subs_program_assigner_maps_daily_news_to_elijah(self):
        text = (
            "請 Someone 翻譯3集日日有新知（今天也要學新知），片長10分，"
            "預計做1時，從6/18（四）08:41起算，deadline為6/18（四）09:41，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["assigner"], "Elijah Salie")

    def test_subs_program_assigner_maps_daai_health_to_alex(self):
        text = (
            "請 Alex Chen 翻譯3集大愛真健康（功能性訓練），片長10分，"
            "預計做8時，deadline等手上工作完成後再給，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["assigner"], "Alex Chen")

    def test_subs_program_assigner_maps_shared_horizon_to_alex(self):
        text = (
            "上一個任務已完成，我要接著翻譯風月同天(第4集獅子山篇)，片長6分鐘，"
            "預計做6小時，由9/16（三）8:27起算，deadline為9/16（三）15:27，謝謝。"
        )

        parsed = text_to_json.parse_source_text(text, [], 2026)

        self.assertEqual(parsed[0]["assigner"], "Alex Chen")

    def test_subs_program_assigner_preserves_leading_episode_count(self):
        text = (
            "請 Someone 翻譯3集我的阿公阿媽做慈濟, 長度7分, "
            "預計翻譯5時45分，從4/28（二）16:10起算，deadline為4/29(三) 10:00，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["assigner"], "Emily Ding")
        self.assertEqual(parsed[0]["name"], "3集我的阿公阿媽做慈濟")

    def test_subs_program_assigner_maps_daai_documentary_to_evelyn(self):
        text = (
            "請\n"
            "Alex Chen 翻譯大愛全紀實 (好好吃飯) 4 個短版,  長度21分, "
            "預計翻譯16時48分, deadline等手上工作完成後再給~\n\n"
            "好好吃飯\n"
            "https://www.youtube.com/watch?v=0qhuyXC-__o\n"
            "(1)01:28-08:50 (7m22s)\n"
            "(2)10:24-13:39 (3m15s)\n"
            "(3)13:39-19:16 (5m37s)\n"
            "(4)19:17-23:30 (4m13s)\n\n"
            "20'27"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Evelyn")
        self.assertEqual(task["name"], "大愛全紀實 (好好吃飯) 4 個短版")
        self.assertEqual(get_task_content_seconds(task), 1260)
        self.assertEqual(get_task_work_minutes(task), 1008)

    def test_parse_source_text_subs_accepts_total_content_duration(self):
        text = (
            "接下來請 Alex Chen 翻譯3集我的阿公阿媽做慈濟，片長合計9分，"
            "預計做7 時 12 分，從6/2（二）13:30起算，deadline 為 6/3（三）11:45，謝謝 ~"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Emily Ding")
        self.assertEqual(get_task_content_seconds(task), 540)
        self.assertEqual(get_task_work_minutes(task), 432)
        self.assertEqual(normalize_stages(task)[0]["deadline"], "2026-06-03T03:45:00Z")

    def test_parse_source_text_subs_accepts_minutes_suffix_and_start_alias(self):
        text = (
            "請 Alex Chen 翻譯3集日日有新知，預計做7小時12分鐘，"
            "從6/18(四) 08:41開始算，deadline為6/18 (四)16:53，謝謝~"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Elijah Salie")
        self.assertEqual(get_task_work_minutes(task), 432)
        self.assertEqual(normalize_stages(task)[0]["startAt"], "2026-06-18T00:41:00Z")
        self.assertEqual(normalize_stages(task)[0]["deadline"], "2026-06-18T08:53:00Z")

    def test_parse_source_text_subs_alt_format(self):
        text = (
            "張牧軒接下來請翻譯三集精舍日常(怡師父03叢林作息。自我修正、怡師父04－新手典座。資深傳承、"
            "怡師父05種菜修行。種希望 )，片長10分29秒，預計做8小時24分，由5/18（一）08:36起算，"
            "deadline為5/19(二) 9:00，謝謝。"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(get_task_type(task), "subs")
        self.assertEqual(task["assigner"], "張牧軒 Shawn")
        self.assertEqual(get_task_work_minutes(task), 504)
        self.assertEqual(get_task_content_seconds(task), 629)

    def test_parse_source_text_subs_hour_only_with_day_note(self):
        text = (
            "請 Alex Chen 翻譯人文講堂 (送一份專業的禮物 職涯發光 - 方植永) 6 個短版, 長度20分, "
            "預計做16時(2天), 從5/28（四）11:40起算，deadline 6/1(一)11:40，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(get_task_type(task), "subs")
        self.assertEqual(task["assigner"], "Evelyn")
        self.assertEqual(get_task_work_minutes(task), 960)
        self.assertIn("6 個短版", task["name"])

    def test_parse_source_text_subs_uses_program_selection_title(self):
        text = (
            "請\n"
            "Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝：\n\n"
            "【大愛學漢醫】 排氣不停 中醫有解 - 20221201\n"
            "https://www.youtube.com/watch?v=DonrkiEXESs"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(task["name"], "大愛學漢醫 (排氣不停 中醫有解)")
        self.assertEqual(task["assigner"], "Syharn Shen")
        self.assertEqual(get_task_work_minutes(task), 576)
        self.assertEqual(get_task_content_seconds(task), 720)
        self.assertNotIn("deadline", normalize_stages(task)[0])

    def test_parse_source_text_subs_strips_program_selection_pipe_metadata(self):
        text = (
            "請\n"
            "Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝：\n\n"
            "【大愛學漢醫】 吃出肺活力 — 肺癌照護 | 莊佳穎 | 大愛學漢醫 | 20220823\n"
            "https://www.youtube.com/watch?v=example"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["name"], "大愛學漢醫 (吃出肺活力 — 肺癌照護)")

    def test_parse_source_text_subs_strips_program_selection_prefix_without_title_line(self):
        text = "請 Alex Chen 翻譯以下節目部選的大愛學漢醫，片長12分，預計做9小時36分，謝謝："
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(parsed[0]["name"], "大愛學漢醫")
        self.assertEqual(parsed[0]["assigner"], "Syharn Shen")

    def test_parse_source_text_subs_accepts_spaced_weekday_parentheses(self):
        text = (
            "請\n"
            "Alex Chen 翻譯大愛學漢醫 (排氣不停 中醫有解)，片長12分，預計做9小時36分，"
            "從6/8 (一) 14:43起算，deadline為6/9 (二) 16:20 ，謝謝~"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        stage = normalize_stages(parsed[0])[0]
        self.assertEqual(stage["startAt"], "2026-06-08T06:43:00Z")
        self.assertEqual(stage["deadline"], "2026-06-09T08:20:00Z")

    def test_parse_source_text_subs_supports_tzu_chi_story_mapping(self):
        text = (
            "Alex Chen接下來請Alex翻譯 慈濟的故事(臺北的第二個家 、感念臺北因緣 、講藥師經結緣)，"
            "長24分48秒，預計做19小時51分，由6/12（五）15:00起算，deadline為6/17(三) 9:51，謝謝。"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        stage = normalize_stages(task)[0]
        self.assertEqual(task["assigner"], "張牧軒 Shawn")
        self.assertEqual(task["name"], "慈濟的故事(臺北的第二個家 、感念臺北因緣 、講藥師經結緣)")
        self.assertEqual(get_task_content_seconds(task), 1488)
        self.assertEqual(get_task_work_minutes(task), 1191)
        self.assertEqual(stage["startAt"], "2026-06-12T07:00:00Z")
        self.assertEqual(stage["deadline"], "2026-06-17T01:51:00Z")

    def test_parse_source_text_subs_uses_pm_deadline_when_pm_differs(self):
        text = (
            "翻譯人文講堂 (送一份專業的禮物 職涯發光 - 方植永) 6 個短版, 長度20分, "
            "預計做16時(2天), 從5/28（四）11:40起算，deadline 6/1(一)10:40，謝謝！"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(normalize_stages(task)[0]["deadline"], "2026-06-01T02:40:00Z")
        self.assertEqual(
            task.get("__warning__", ""),
            "Warning: PM deadline differs; keeping PM deadline (PM: 2026-06-01 Mon 10:40, computed: 2026-06-01 Mon 11:40).",
        )

    def test_parse_source_text_subs_supports_daai_doctor_owner(self):
        text = (
            "請Emily Ding翻譯三集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈），"
            "片長共6分04秒，預計翻譯6時04分，deadline等手上工作完成後再給，謝謝~"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Alex Chen")
        self.assertEqual(
            task["name"],
            "三集大愛醫生館（不是潰瘍的十二指腸出血 + 壯年出血在腦內 + 腎癌迷走下腔靜脈）",
        )
        self.assertEqual(get_task_content_seconds(task), 364)
        self.assertEqual(get_task_work_minutes(task), 364)
        self.assertNotIn("deadline", normalize_stages(task)[0])

    def test_parse_subs_accepts_program_inside_outer_parentheses(self):
        text = (
            "請 Alex Chen 翻譯 (人文講堂 - 醫院裡的急先鋒 - 胡勝川) 1個短版, "
            "長度7分, 預計翻譯5時36分, deadline 等手上工作完成後再給~\n"
            "醫院裡的急先鋒 - 胡勝川\n"
            "https://www.youtube.com/watch?v=uNLh5_XtZq8\n"
            "01:35-05:33 + 19:22-22:07 (6m43s)"
        )

        task = text_to_json.parse_source_text(text, [], 2026)[0]

        self.assertEqual(task["assigner"], "Evelyn")
        self.assertEqual(task["name"], "人文講堂 (醫院裡的急先鋒 - 胡勝川) 1個短版")
        self.assertEqual(get_task_work_minutes(task), 336)

    def test_parse_source_text_groups_daai_doctor_clip_blocks_into_single_task(self):
        text = (
            "【大愛醫生館】 胰管狹窄 胰臟腫脹 20260527\n"
            "https://www.youtube.com/watch?v=uhHmxU3e7Ew\n"
            "06:44-09:10 (2分26秒)\n"
            "【大愛醫生館】 頭痛的背影 20260526\n"
            "https://www.youtube.com/watch?v=8DGC63T7GkY\n"
            "07:57-09:26 (1分29秒)\n"
            "【大愛醫生館】 崩解的膝平臺 20260525\n"
            "https://www.youtube.com/watch?v=rfOTDuC_TFE\n"
            "07:37-09:10 (1分33秒)\n"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Alex Chen")
        self.assertEqual(
            task["name"],
            "3集大愛醫生館（胰管狹窄 胰臟腫脹 + 頭痛的背影 + 崩解的膝平臺）",
        )
        self.assertEqual(get_task_content_seconds(task), 328)
        self.assertEqual(get_task_type(task), "subs")
        self.assertNotIn("stages", task)

    def test_parse_source_text_groups_known_program_clip_blocks_into_single_task(self):
        text = (
            "【大愛真健康】 65+必練：不傷膝蓋、不用跳也能大爆汗的低衝擊有氧！全身燃脂超有感，找回輕盈好體力 20260626\n"
            "https://youtu.be/YkBI7Jx0IJk\n"
            "00:00-02:30 (2分30秒)\n"
            "【大愛真健康】 背影看起來老十歲？3招美背有氧操，甩掉厚實後背、消除虎背熊腰 20260625\n"
            "https://youtu.be/8lSJ7tBDaKc\n"
            "00:00-01:45 (1分45秒)\n"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Alex Chen")
        self.assertEqual(
            task["name"],
            "2集大愛真健康（65+必練：不傷膝蓋、不用跳也能大爆汗的低衝擊有氧！全身燃脂超有感，找回輕盈好體力 + 背影看起來老十歲？3招美背有氧操，甩掉厚實後背、消除虎背熊腰）",
        )
        self.assertEqual(get_task_content_seconds(task), 255)
        self.assertEqual(get_task_type(task), "subs")
        self.assertNotIn("stages", task)

    def test_parse_source_text_groups_known_program_pipe_titles_into_single_task(self):
        text = (
            "65+必練：不傷膝蓋、不用跳也能大爆汗的低衝擊有氧！全身燃脂超有感，找回輕盈好體力｜有氧減脂｜大愛真健康｜ 20260626\n\n"
            "背影看起來老十歲？3招美背有氧操，甩掉厚實後背、消除虎背熊腰｜有氧減脂｜大愛真健康｜ 20260625\n\n"
            "手一揮贅肉跟著晃？3招手臂減脂操，改善掰掰袖，告別手臂無力感｜有氧減脂｜大愛真健康｜20260624"
        )
        parsed = text_to_json.parse_source_text(text, [], 2026)
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(task["assigner"], "Alex Chen")
        self.assertEqual(
            task["name"],
            "3集大愛真健康（65+必練：不傷膝蓋、不用跳也能大爆汗的低衝擊有氧！全身燃脂超有感，找回輕盈好體力 + 背影看起來老十歲？3招美背有氧操，甩掉厚實後背、消除虎背熊腰 + 手一揮贅肉跟著晃？3招手臂減脂操，改善掰掰袖，告別手臂無力感）",
        )
        self.assertNotIn("contentSeconds", task)
        self.assertEqual(get_task_type(task), "subs")
        self.assertNotIn("stages", task)

    def test_parse_subs_assignment_uses_pipe_titles_in_parentheses(self):
        text = (
            "請\n"
            "Alex Chen 翻譯3集日日有新知:\n\n"
            "細嚼慢嚥的方法｜日日有新知｜李毅｜20240625\n"
            "我是泡芙人嗎？怎麼辦？｜日日有新知｜李毅｜ 20231108\n"
            "100％純果汁和體重的關聯｜日日有新知｜李毅｜20240711\n\n"
            "片長共有9分鐘，預計做7小時12分鐘，完成手上的工作再給deadline，感恩~"
        )

        task = text_to_json.parse_source_text(text, [], 2026)[0]

        self.assertEqual(
            task["name"],
            "3集日日有新知（細嚼慢嚥的方法 + 我是泡芙人嗎？怎麼辦？ + 100％純果汁和體重的關聯）",
        )
        self.assertEqual(task["assigner"], "Elijah Salie")
        self.assertEqual(get_task_content_seconds(task), 540)
        self.assertEqual(get_task_work_minutes(task), 432)

    def test_subs_assigner_is_grouped_by_assigner(self):
        self.assertEqual(
            list(SUBS_PROGRAM_ASSIGNERS.items()),
            [
                ("大愛醫生館", "Alex Chen"),
                ("大愛真健康", "Alex Chen"),
                ("風月同天", "Alex Chen"),
                ("我的阿公阿媽做慈濟", "Emily Ding"),
                ("人文講堂", "Evelyn"),
                ("心靈講座", "Evelyn"),
                ("大愛全紀實", "Evelyn"),
                ("大愛學漢醫", "Syharn Shen"),
                ("報獎戲劇字幕和劇本", "Syharn Shen"),
                ("日日有新知", "Elijah Salie"),
                ("集日日有新知", "Elijah Salie"),
                ("慈濟的故事", "張牧軒 Shawn"),
                ("精舍日常", "張牧軒 Shawn"),
            ],
        )

    def test_parse_source_text_custom_minutes_format(self):
        parsed = text_to_json.parse_source_text(
            "開會 50分",
            [{"id": "1", "name": "root"}],
            2026,
        )
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(task["id"], "2")
        self.assertEqual(get_task_type(task), "custom")
        self.assertEqual(task["name"], "開會")
        self.assertEqual(get_task_work_minutes(task), 50)

    def test_parse_source_text_custom_hours_minutes_format(self):
        parsed = text_to_json.parse_source_text(
            "開會 1時20分",
            [{"id": "1", "name": "root"}],
            2026,
        )
        self.assertEqual(len(parsed), 1)
        task = parsed[0]
        self.assertEqual(get_task_type(task), "custom")
        self.assertEqual(task["name"], "開會")
        self.assertEqual(get_task_work_minutes(task), 80)

    def test_apply_extension_work_rule_adjusts_inserted_extension_minutes(self):
        task = {
            "id": "3",
            "name": "extension",
            "stages": [{"workMinutes": 60}],
        }
        text_to_json.apply_extension_work_rule(task)
        self.assertEqual(get_task_work_minutes(task), 50)

    def test_news_1h45_stores_1h40_after_bonus_and_factor(self):
        parsed = text_to_json.parse_source_text("Alex Chen: 測試新聞 1:45", [], 2026)
        task = parsed[0]
        text_to_json.apply_extension_work_rule(task)
        self.assertEqual(get_task_work_minutes(task), 100)

    def test_parse_notes_input_bullet_list(self):
        text = (
            '• "上肢" referred to arms rather than upper body.\n'
            '• "軟" referred to physical weakness/instability rather than tiredness.\n'
        )
        notes = text_to_json.parse_notes_input(text)
        self.assertEqual(
            notes,
            [
                '"上肢" referred to arms rather than upper body.',
                '"軟" referred to physical weakness/instability rather than tiredness.',
            ],
        )

    def test_append_notes_under_parent(self):
        tasks = [
            {"id": "1", "name": "A"},
            {"id": "2", "name": "B"},
        ]
        inserted = text_to_json.append_notes_under_parent(tasks, "2", ["note 1", "note 2"])
        self.assertTrue(inserted)
        self.assertEqual(tasks[1]["notes"], ["note 1", "note 2"])

    def test_append_notes_under_extension_target(self):
        tasks = [
            {
                "id": "1",
                "name": "A",
                "stages": [
                    {
                        "extensions": [
                            {"name": "Ext A", "workMinutes": 50},
                            {"name": "Ext B", "workMinutes": 60},
                        ]
                    }
                ],
            }
        ]
        inserted = text_to_json.append_notes_under_parent(tasks, "1::extension::1", ["note 1"])
        self.assertTrue(inserted)
        self.assertEqual(tasks[0]["stages"][0]["extensions"][1]["notes"], ["note 1"])

    def test_normalize_task_shape_moves_assignee_into_stages(self):
        task = {
            "id": "1",
            "name": "Parent",
            "assigner": "Evelyn",
            "assignee": "Alex",
        }
        normalized = text_to_json.normalize_task_shape(task)
        self.assertEqual(
            normalized,
            {
                "id": "1",
                "name": "Parent",
                "assigner": "Evelyn",
                "stages": [{"assignee": "Alex"}],
            },
        )

    def test_normalize_task_shape_moves_flat_fields_into_stages(self):
        task = {
            "id": "1",
            "name": "Parent",
            "type": "subs",
            "assignee": "Alex",
            "startAt": "2026-06-02T05:40:00Z",
            "deadline": "2026-06-03T03:40:00Z",
            "workMinutes": 960,
            "contentSeconds": 1200,
        }
        normalized = text_to_json.normalize_task_shape(task)
        self.assertNotIn("assignee", normalized)
        self.assertNotIn("startAt", normalized)
        self.assertNotIn("deadline", normalized)
        self.assertNotIn("workMinutes", normalized)
        self.assertEqual(normalized["contentSeconds"], 1200)
        self.assertEqual(normalized["type"], "subs")
        self.assertEqual(
            normalized["stages"],
            [
                {
                    "assignee": "Alex",
                    "startAt": "2026-06-02T05:40:00Z",
                    "deadline": "2026-06-03T03:40:00Z",
                    "workMinutes": 960,
                }
            ],
        )

    def test_normalize_task_shape_moves_stage_content_seconds_to_task(self):
        task = {
            "id": "1",
            "name": "Parent",
            "type": "subs",
            "stages": [
                {
                    "assignee": "Alex",
                    "startAt": "2026-06-02T05:40:00Z",
                    "deadline": "2026-06-03T03:40:00Z",
                    "workMinutes": 960,
                    "contentSeconds": 1200,
                }
            ],
        }
        normalized = text_to_json.normalize_task_shape(task)
        self.assertEqual(normalized["contentSeconds"], 1200)
        self.assertEqual(
            normalized["stages"],
            [
                {
                    "assignee": "Alex",
                    "startAt": "2026-06-02T05:40:00Z",
                    "deadline": "2026-06-03T03:40:00Z",
                    "workMinutes": 960,
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()
