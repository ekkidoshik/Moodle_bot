import unittest
from datetime import date
from import_schedule import build_snapshot
from sync_schedule import grid_lesson_kind

class ScheduleKindTests(unittest.TestCase):
    def test_grid_reads_source_label(self):
        for raw, expected in [("Лекция", "Лекция"), ("сем.", "Семинар"),
                              ("Консультация", "Консультация"), ("Зачет", "Зачёт"),
                              ("Экзамен", "Экзамен")]:
            with self.subTest(raw=raw):
                self.assertEqual(grid_lesson_kind({"D2": "Математика", "Z2": raw}), ("Z2", expected))

    def test_named_source_and_unknown_types(self):
        self.assertEqual(grid_lesson_kind({"LessonTypeName": "л."}), ("LessonTypeName", "Лекция"))
        self.assertEqual(grid_lesson_kind({"LessonTypeName": "Защита проекта"}), ("LessonTypeName", "Защита проекта"))
        self.assertEqual(grid_lesson_kind({"D2": "Семинар", "SectorName": "С"}), (None, ""))
        self.assertEqual(grid_lesson_kind({"Z2": "Лекция", "X2": "Семинар"}), (None, ""))

    def test_snapshot_preserves_types_and_old_csv(self):
        day = date(2026, 12, 22)
        row = {"Дата": "22.12.2026", "Время": "09:00", "Аудитория": "321",
               "Цикл": "", "Дисциплина": "Математика", "Преподаватели": "Преподаватель", "Группы": "м104"}
        snapshot = build_snapshot([row, {**row, "Вид занятия": "лек."},
                                   {**row, "Тип занятия": "семинар"}], day, day, require_all_groups=False)
        self.assertEqual([x.get("kind") for x in snapshot["groups"]["m104"]],
                         [None, "Лекция", "Семинар"])
        self.assertTrue(all(x["title"] == "Математика" for x in snapshot["groups"]["m104"]))

if __name__ == "__main__":
    unittest.main()
