import unittest

from signetrail.adapters import normalize


class AdapterTests(unittest.TestCase):
    def test_openai_tool_call_normalizes(self) -> None:
        event = normalize(
            "openai_tools",
            {
                "type": "function",
                "actor_id": "agent-1",
                "job_id": "job-1",
                "function": {"name": "write_file", "arguments": "{\"path\": \"a.txt\"}"},
            },
        )
        self.assertEqual(event.event_type, "tool_call")
        self.assertEqual(event.payload["tool"], "write_file")
        self.assertEqual(event.payload["args"]["path"], "a.txt")
        self.assertEqual(event.runtime, "openai_tools")

    def test_anthropic_tool_use_normalizes(self) -> None:
        event = normalize(
            "anthropic_tools",
            {
                "type": "tool_use",
                "actor_id": "agent-2",
                "job_id": "job-1",
                "name": "read_file",
                "input": {"path": "b.txt"},
            },
        )
        self.assertEqual(event.event_type, "tool_call")
        self.assertEqual(event.payload["tool"], "read_file")
        self.assertEqual(event.runtime, "anthropic_tools")

    def test_generic_permission_change_normalizes(self) -> None:
        event = normalize(
            "generic",
            {
                "event_type": "permission_change",
                "actor_id": "agent-3",
                "job_id": "job-1",
                "to_level": "admin",
            },
        )
        self.assertEqual(event.event_type, "permission_change")
        self.assertEqual(event.payload["to_level"], "admin")


if __name__ == "__main__":
    unittest.main()
