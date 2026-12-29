from unittest import TestCase
from unittest.mock import patch
import os
import json
from urllib.error import HTTPError
import pulse
import gpt_review as g


class TestReports(TestCase):
    def setUp(self):
        self.db = pulse.connect(":memory:")
        self.addCleanup(self.db.close)
        self.enterContext(patch.dict(os.environ,OPENAI_API_KEY="test-key"))
        self.net = self.enterContext(patch.object(g,"urlopen"))

    def seed(self):
        self.db.execute("INSERT INTO trials VALUES('BTC',5,0,1,'98765',120,'hidden-id',1,'99999')")
        g.handle(self.db,"/gpt_on",300)

    def test_denied(self):
        with patch.object(pulse.config,"TELEGRAM_CHAT_ID","123"):
            self.assertIsNone(pulse.command(self.db,{"chat":{"id":1,"type":"private"},
                                                   "from":{"id":1},"text":"/gpt_on"},"pin"))
        self.assertIn("выключен",g.handle(self.db,"/review",300))
        g.handle(self.db,"/gpt_on",300)
        self.assertIn("Нет закрытых",g.handle(self.db,"/review",300))
        self.seed()
        g.handle(self.db,"/gpt_off",300)
        self.assertIn("выключен",g.handle(self.db,"/review",300))
        os.environ["OPENAI_API_KEY"]=""
        self.assertIn("Нет OPENAI",g.handle(self.db,"/gpt_on",300))
        self.net.assert_not_called()

    def test_payload(self):
        self.seed()
        self.net.return_value.__enter__.return_value.read.return_value = json.dumps({
            "status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]})
        self.assertIn("ok",g.handle(self.db,"/review",300))
        data = json.loads(self.net.call_args.args[0].data)
        self.assertFalse(data["store"])
        self.assertEqual(json.loads(data["input"])[0]["closed"],1)
        for value in ("test-key","98765","99999","hidden-id"):
            self.assertNotIn(value,data["input"])

    def test_limit(self):
        self.seed()
        self.net.side_effect=HTTPError("hidden",401,"test-key",{},None)
        for _ in range(5):
            result=g.handle(self.db,"/review",300)
            self.assertIn("401",result)
            self.assertNotIn("test-key",result)
        self.assertIn("Лимит",g.handle(self.db,"/review",300))
        self.assertEqual(self.net.call_count,5)
        self.assertIn("401",g.handle(self.db,"/review",21*3600))
