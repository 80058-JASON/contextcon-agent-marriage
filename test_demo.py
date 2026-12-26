import io
import unittest
from contextlib import redirect_stdout

import demo


class RegistrarTests(unittest.TestCase):
    def test_requires_both_current_vows(self):
        class Client(demo.MockClient):
            def call(self, name, a):
                result = super().call(name, a)
                if name == "memory_search" and a["query"].startswith("VOW "):
                    first, second = result["results"]
                    result["results"] = recall(first, second)
                return result

        for case, recall in {
            "single": lambda a, b: [a],
            "duplicate": lambda a, b: [b, b],
            "note": lambda a, b: [{"text": "Nova and Orbit met"}],
            "other ceremony": lambda a, b: [a, dict(b, memory=b["memory"].replace("EIM-", "OLD-"))],
            "no consent": lambda a, b: [a, dict(b, memory=b["memory"].replace("explicit", "absent"))],
            "same writer": lambda a, b: [a, dict(b, agent_id="couple-a")],
            "wrong kind": lambda a, b: [a, dict(b, metadata={"kind": "note"})],
        }.items():
            with self.subTest(case=case), redirect_stdout(io.StringIO()):
                client = Client()
                with self.assertRaisesRegex(AssertionError, "registrar could not find both vows"):
                    demo.run(client, "demo", "Nova", "Orbit")
                self.assertEqual([m["agent_id"] for m in client.memories], ["couple-a", "couple-b"])
