"""Simulated Railway startup using temporary storage and offline Telegram/Binance."""
import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import pulse
import gpt_review


class Startup(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, RAILWAY_SERVICE_ID="test",
                                     RAILWAY_VOLUME_MOUNT_PATH="/data",
                                     TELEGRAM_BOT_TOKEN=" 123:dummy ",
                                     OPENAI_API_KEY="",OPENAI_MODEL=""))
        self.enterContext(patch.object(pulse.config,"TELEGRAM_CHAT_ID","42"))

    def test_requirements(self):
        self.assertEqual(pulse.startup(),("123:dummy","/data/journal.sqlite"))
        for var in ("RAILWAY_VOLUME_MOUNT_PATH","TELEGRAM_BOT_TOKEN"):
            with patch.dict(os.environ,{var:""}), self.assertRaises(SystemExit):
                pulse.startup()
        for bad in ("0","012","@name","-123",""):
            with patch.object(pulse.config,"TELEGRAM_CHAT_ID",bad), self.assertRaises(SystemExit):
                pulse.startup()

    def test_restart_offline(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"journal.sqlite"
        responses=[]
        frames = [[i*60000,"100","102","99","101","2",i*60000+59999,"201"] for i in range(36)]
        message={"from":{"id":42},"chat":{"id":42,"type":"private"}}
        def fake(url,payload=None):
            if "klines" in url:
                return frames
            method = url.split("/")[-1]
            if method == "getMe":
                return {"ok":True,"result":{"id":123,"username":"demo_fixture"}}
            if method == "getUpdates":
                if payload["offset"]==0:
                    cmd = "/start"
                elif payload["offset"]==2:
                    cmd = "/status"
                else:
                    raise AssertionError("Unexpected polling")
                return {"ok":True,"result":[{"update_id":1 if cmd=="/start" else 2,
                                               "message":dict(message,text=cmd)}]}
            self.assertEqual(method,"sendMessage")
            responses.append(payload["text"])
            raise StopIteration

        real_connect = pulse.connect
        with patch.object(pulse,"request",side_effect=fake), patch.object(pulse,"Thread"), \
             patch.object(gpt_review,"urlopen") as api, patch("builtins.print"):
            for _ in range(2):
                db = real_connect(path)
                with patch.object(pulse,"connect",return_value=db) as connect, self.assertRaises(StopIteration):
                    pulse.run()
                connect.assert_called_once_with("/data/journal.sqlite")
                if len(responses)==1:
                    with patch.object(pulse.time,"time",return_value=2103):
                        pulse.tick(db,35)
                db.close()
            api.assert_not_called()
        self.assertIn("включено",responses[0])
        self.assertIn("Включено",responses[1])
        self.assertEqual(responses[1].count("данные полные"),3)
        db=real_connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM candles").fetchone()[0],105)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM trials").fetchone()[0],3)

    def test_default_model(self):
        with patch.object(gpt_review,"urlopen") as network:
            network.return_value.__enter__.return_value.read.return_value = '{"status":"incomplete"}'
            gpt_review.ask("fake",[])
            payload = pulse.json.loads(network.call_args.args[0].data)
            self.assertEqual(payload["model"],"gpt-6-luna")
            self.assertEqual(payload["reasoning"]["effort"],"low")
