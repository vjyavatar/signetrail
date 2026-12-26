import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER_NAME = "io.github.vjyavatar/signetrail"


class PackagingTests(unittest.TestCase):
    def test_server_json_matches_local_python_mcp_pattern(self) -> None:
        server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(server["$schema"], "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json")
        self.assertEqual(server["name"], SERVER_NAME)
        self.assertLessEqual(len(server["description"]), 100)
        self.assertEqual(server["version"], "0.3.0")
        self.assertNotIn("repository", server)
        package = server["packages"][0]
        self.assertEqual(package["registryType"], "pypi")
        self.assertEqual(package["registryBaseUrl"], "https://pypi.org")
        self.assertEqual(package["identifier"], "signetrail")
        self.assertEqual(package["version"], "0.3.0")
        self.assertEqual(package["runtimeHint"], "uvx")
        self.assertEqual(package["transport"]["type"], "stdio")
        self.assertEqual(package["packageArguments"], [{"type": "positional", "value": "mcp"}])
        remote = server["remotes"][0]
        self.assertEqual(remote["type"], "streamable-http")
        self.assertEqual(remote["url"], "https://signetrail-mcp.onrender.com/mcp")

    def test_ownership_markers_match_registry_name(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"<!-- mcp-name: {SERVER_NAME} -->", readme)
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["mcpName"], SERVER_NAME)
        self.assertTrue(package["private"])
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('signetrail = "signetrail.cli:main"', pyproject)
        self.assertIn('signetrail-mcp = "signetrail.cli:mcp_entry"', pyproject)

    def test_companion_skill_lists_read_only_tools(self) -> None:
        skill = (ROOT / "skills" / "signetrail" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: signetrail", skill)
        self.assertIn("list_registry", skill)
        self.assertIn("approve_permission", skill)
        self.assertIn("read and oversight", skill.lower())
        self.assertIn("Use when", skill)
        self.assertIn("log_hash", skill)


if __name__ == "__main__":
    unittest.main()
