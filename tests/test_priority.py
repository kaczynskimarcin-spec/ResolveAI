import unittest

from app.services.mock_triage import priority_for


class PriorityTests(unittest.TestCase):
    def test_impact_before_urgency_words(self):
        for text, expected in [
            ("pilne p1: nowa mysz na przyszły tydzień", "low"),
            ("problem z portem 120", "medium"),
            ("nie mogę pracować, zamiennik dostanę za tydzień", "medium"),
            ("całe piętro bez sieci, mam dostępny zamiennik", "high"),
            ("wysyłka jest zatrzymana", "high"),
            ("awaria u 67 osób", "high"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(priority_for(text, "hardware"), expected)

    def test_sensitive_requests(self):
        self.assertEqual(priority_for("za tydzień", "security"), "high")
        self.assertEqual(priority_for("offboarding dziś", "access"), "high")
        self.assertEqual(priority_for("reset hasła za tydzień", "access"), "medium")
