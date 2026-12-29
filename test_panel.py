import os
from unittest import TestCase
from unittest.mock import patch
import panel
import pulse


class Panel(TestCase):
    def setUp(self):
        self.db = pulse.connect(":memory:")
        self.addCleanup(self.db.close)
        self.enterContext(patch.object(pulse.config,"TELEGRAM_CHAT_ID","123"))
        self.enterContext(patch.dict(os.environ,OPENAI_API_KEY="dummy"))

    def press(self, text):
        msg={"from":{"id":123},"chat":{"id":123,"type":"private"},"text":text}
        return pulse.command(self.db,msg,"pin")

    def labels(self):
        return [b["text"] for row in panel.keyboard(self.db)["keyboard"] for b in row]

    def test_home(self):
        self.assertIn(panel.START,self.labels())
        self.press(panel.START)
        self.assertIn(panel.PAUSE,self.labels())
        self.press(panel.PAUSE)
        for text in ("/menu",panel.HOME,panel.HELP,panel.STATUS):
            self.press(text)
            self.assertIn(panel.START,self.labels())
            self.assertEqual(pulse.get(self.db,"active"),"0")

    def test_walk(self):
        with patch.object(pulse,"chart",return_value=b"image") as chart:
            for label in (panel.CHARTS,panel.RESULTS):
                self.press(label)
                for key in self.labels():
                    result=self.press(key)
                    self.assertTrue(result)
                    self.assertNotIn("Не узнал",str(result))
            self.assertEqual(chart.call_count,6)
            self.assertIn(panel.CHARTS,self.labels())
            self.assertEqual(self.press("График BTC 15"),b"image")

    def test_gpt_navigation_does_not_send(self):
        with patch("gpt_review.urlopen") as network:
            for text in (panel.GPT,panel.ON,panel.HOME,"Разбор GPT"):
                self.press(text)
            self.assertIn(panel.REPORT,self.labels())
            self.press(panel.OFF)
            self.assertNotIn(panel.REPORT,self.labels())
            network.assert_not_called()

    def test_safe_format(self):
        self.assertEqual(panel.html("A & B\n<b>"),"<b>A &amp; B</b>\n&lt;b&gt;")
