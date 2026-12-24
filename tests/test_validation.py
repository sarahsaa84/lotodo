"""Unit tests for input validation (PB-03, PB-07, PB-08)."""

import unittest

from app.validation import (
    DESCRIPTION_MAX,
    TITLE_MAX,
    ValidationError,
    validate_login,
    validate_signup,
    validate_task_input,
    validate_task_update,
)

# What a new task gets when nothing but a title is sent.
NO_TAGS = {"category": None, "important": False, "due_date": None, "due_time": None}


class TestValidTasks(unittest.TestCase):
    def test_title_only(self):
        self.assertEqual(validate_task_input({"title": "Buy bread"}),
                         {"title": "Buy bread", "description": None, "priority": "Medium", **NO_TAGS})

    def test_title_and_description_are_trimmed(self):
        self.assertEqual(validate_task_input({"title": "  Gym  ", "description": " leg day "}),
                         {"title": "Gym", "description": "leg day", "priority": "Medium", **NO_TAGS})

    def test_title_at_max_length(self):
        self.assertEqual(len(validate_task_input({"title": "a" * TITLE_MAX})["title"]), TITLE_MAX)

    def test_blank_description_becomes_none(self):
        for desc in (None, "", "   \n "):
            with self.subTest(desc=desc):
                self.assertIsNone(validate_task_input({"title": "x", "description": desc})["description"])

    def test_description_keeps_newlines(self):
        d = validate_task_input({"title": "x", "description": "line 1\nline 2"})["description"]
        self.assertEqual(d, "line 1\nline 2")

    def test_other_fields_are_ignored(self):
        cleaned = validate_task_input({"title": "x", "status": "done", "tag": "home",
                                       "starred": True, "deadline": "2026-11-06", "id": 7})
        self.assertEqual(cleaned, {"title": "x", "description": None, "priority": "Medium", **NO_TAGS})


class TestInvalidTasks(unittest.TestCase):
    def assertFieldError(self, data, field):
        with self.assertRaises(ValidationError) as ctx:
            validate_task_input(data)
        self.assertIn(field, ctx.exception.errors)

    def test_missing_title(self):
        self.assertFieldError({}, "title")

    def test_empty_and_whitespace_titles(self):
        for title in ("", "   ", "\t\n", "\u3000"):
            with self.subTest(title=repr(title)):
                self.assertFieldError({"title": title}, "title")

    def test_non_string_title(self):
        for title in (123, None, ["a"], {"a": 1}, True):
            with self.subTest(title=title):
                self.assertFieldError({"title": title}, "title")

    def test_too_long_title(self):
        self.assertFieldError({"title": "a" * (TITLE_MAX + 1)}, "title")

    def test_control_characters_in_title(self):
        for title in ("a\nb", "a\x00b", "a\x1bb"):
            with self.subTest(title=repr(title)):
                self.assertFieldError({"title": title}, "title")

    def test_too_long_description(self):
        self.assertFieldError({"title": "x", "description": "a" * (DESCRIPTION_MAX + 1)}, "description")

    def test_non_string_description(self):
        self.assertFieldError({"title": "x", "description": 5}, "description")

    def test_body_not_an_object(self):
        for body in ([], "title", 1, None):
            with self.subTest(body=body):
                with self.assertRaises(ValidationError):
                    validate_task_input(body)


class TestTaskUpdate(unittest.TestCase):
    """Edits send only the fields that change (Sprint 2)."""

    def assertFieldError(self, data, field):
        with self.assertRaises(ValidationError) as ctx:
            validate_task_update(data)
        self.assertIn(field, ctx.exception.errors)

    def test_only_sent_fields_are_returned(self):
        self.assertEqual(validate_task_update({"title": " New "}), {"title": "New"})
        self.assertEqual(validate_task_update({"description": "d"}), {"description": "d"})
        self.assertEqual(validate_task_update({"status": "done"}), {"status": "done"})

    def test_title_description_and_status_together(self):
        self.assertEqual(
            validate_task_update({"title": "a", "description": " b ", "status": "todo"}),
            {"title": "a", "description": "b", "status": "todo"},
        )

    def test_description_can_be_cleared(self):
        for desc in (None, "", "   "):
            with self.subTest(desc=desc):
                self.assertEqual(validate_task_update({"description": desc}), {"description": None})

    def test_new_title_follows_the_same_rules_as_add(self):
        for title in ("", "   ", None, 5, "a" * (TITLE_MAX + 1), "a\nb"):
            with self.subTest(title=repr(title)):
                self.assertFieldError({"title": title}, "title")

    def test_invalid_description(self):
        self.assertFieldError({"description": "a" * (DESCRIPTION_MAX + 1)}, "description")
        self.assertFieldError({"description": 7}, "description")

    def test_status_must_be_todo_or_done(self):
        for status in ("finished", "DONE", "", None, True, 1, ["done"]):
            with self.subTest(status=status):
                self.assertFieldError({"status": status}, "status")

    def test_priority_must_be_low_medium_or_high(self):
        for priority in ("Low", "Medium", "High"):
            self.assertEqual(validate_task_update({"priority": priority}), {"priority": priority})
        for priority in ("high", "Urgent", "", None, 2, ["High"]):
            with self.subTest(priority=priority):
                self.assertFieldError({"priority": priority}, "priority")
                with self.assertRaises(ValidationError):
                    validate_task_input({"title": "x", "priority": priority})

    def test_category_star_date_and_time(self):
        good = {"category": "Study", "important": True, "due_date": "2028-02-29", "due_time": "23:59"}
        self.assertEqual(validate_task_update(good), good)
        self.assertEqual(validate_task_input({"title": "x", **good}),
                         {"title": "x", "description": None, "priority": "Medium", **good})
        cleared = {"category": None, "due_date": None, "due_time": None}
        self.assertEqual(validate_task_update(cleared), cleared)
        for field, values in {
            "category": ("work", "Other", "", 1),
            "important": (1, "true", None),
            "due_date": ("2027-02-29", "24/12/2026", "2026-1-2", "2026-12-24\n", 20261224),
            "due_time": ("24:00", "9:30", "12:60", "12:30\n", 930),
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertFieldError({field: value}, field)

    def test_time_needs_a_date(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_task_input({"title": "x", "due_time": "10:00"})
        self.assertEqual(set(ctx.exception.errors), {"due_time"})

    def test_nothing_to_update(self):
        for body in ({}, {"deadline": "tomorrow"}, {"id": 3, "created_at": "2020-01-01"}):
            with self.subTest(body=body):
                with self.assertRaises(ValidationError):
                    validate_task_update(body)

    def test_other_fields_are_ignored(self):
        self.assertEqual(validate_task_update({"status": "done", "id": 99, "created_at": "x"}),
                         {"status": "done"})

    def test_all_errors_reported_at_once(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_task_update({"title": "", "status": "nope"})
        self.assertEqual(set(ctx.exception.errors), {"title", "status"})

    def test_body_not_an_object(self):
        for body in ([], "title", 1, None):
            with self.subTest(body=body):
                with self.assertRaises(ValidationError):
                    validate_task_update(body)


class TestAuthValidation(unittest.TestCase):
    def test_valid_signup_is_normalised(self):
        self.assertEqual(
            validate_signup({"name": "  Sara   Rahimi ", "email": " Sara@Example.COM ", "password": "lotus2026"}),
            ("Sara Rahimi", "sara@example.com", "lotus2026"),
        )

    def test_signup_errors(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_signup({"name": " ", "email": "not-an-email", "password": "short"})
        self.assertEqual(set(ctx.exception.errors), {"name", "email", "password"})

    def test_login_requires_both_fields(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_login({"identifier": "", "password": ""})
        self.assertEqual(set(ctx.exception.errors), {"identifier", "password"})


if __name__ == "__main__":
    unittest.main()
