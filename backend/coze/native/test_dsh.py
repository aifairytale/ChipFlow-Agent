"""Offline Windows checks for the Studio-only DSH environment and EDA handoff."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dsh_access import DESKTOP, DESKTOP_TOOL, physical_root, project_servers, tool_name, windows_root
from dsh_profiles import DEFAULT, PROFILES, EFFORTS, TOOLS, capabilities, create_profile, permissions
from dsh_windows import eda_config
from install_dsh import cli, windows_env


@unittest.skipUnless(os.name == "nt", "Windows environment")
class StudioDSH(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "jobs/task"
        self.work = self.job / "work"
        self.work.mkdir(parents=True)

    def test_private_home_and_executable(self):
        personal = {"DEEPSEEK_API_KEY": "unused", "DEEPSEEK_BASE_URL": "unused",
                    "DSH_HOME": "unused", "DSH_AGENTS_HOME": "unused",
                    "NODE_OPTIONS": "unused", "USERPROFILE": "unused",
                    "PATH": "unused", "LCEDA_PRO_CLI": "unused"}
        homes = [self.job / "home", self.root / "jobs/other/home"]
        with patch.dict(os.environ, personal):
            first, second = (windows_env(self.root, home) for home in homes)
        self.assertNotIn("unused", json.dumps(first))
        self.assertNotIn("DEEPSEEK_API_KEY", first)
        self.assertNotIn("LCEDA_PRO_CLI", first)
        for key in ("DSH_HOME", "DSH_AGENTS_HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "USERPROFILE", "HOME"):
            self.assertTrue(Path(first[key]).is_relative_to(homes[0]))
            self.assertTrue(Path(second[key]).is_relative_to(homes[1]))
            self.assertNotEqual(first[key], second[key])
        self.assertTrue(all(Path(s).is_relative_to(self.root) for s in cli(self.root)))

    def test_profile_permissions(self):
        self.assertEqual(DEFAULT, "coze-mini")
        self.assertIsNone(eda_config(self.work))
        self.assertNotIn("EDA", json.dumps(capabilities()))
        self.assertNotIn("PowerShell", json.dumps(capabilities()))
        home = self.job / "home"
        for name in PROFILES:
            custom = dict(sandbox="workspace-write", approval="ask") if name == "coze-custom" else None
            chosen = permissions(name, custom)
            path = create_profile(home, name, "deepseek-v4-flash", custom=custom)
            entries = json.loads((path / "cordis.patch.yml").read_text())
            disabled = {item["id"] for item in entries if item.get("disabled")}
            self.assertTrue({"upstream-skills", "session-log-deepseek"} <= disabled)
            self.assertIn("tool-web", disabled)
            llm = next(e["config"] for e in entries if e["id"] == "llm-deepseek")
            self.assertEqual(llm["reasoningEffort"], "low")
            self.assertEqual(llm["thinking"], "enabled")
            if not chosen.terminal:
                self.assertTrue({"tool-pwsh", "tool-bash"} <= disabled)
            plugins = [x["id"] for entry in entries for x in entry.get("insert", [])]
            self.assertEqual(plugins, [])
            self.assertEqual(chosen.approval, "never")

    def test_mode_and_custom_permission_guard(self):
        for name, mode in (("coze-mini", "read-only"), ("coze-standard", "workspace-write"),
                           ("coze-full", "danger-full-access")):
            preset = permissions(name)
            self.assertEqual((preset.sandbox, preset.approval), (mode, "never"))
            for approval in ("ask", "never"):
                result = permissions("coze-custom", dict(sandbox=mode, approval=approval))
                self.assertEqual((result.sandbox, result.approval), (mode, "never"))
                self.assertEqual(result.write, mode != "read-only")
                self.assertEqual(result.terminal, result.write)
                self.assertEqual(result.native_tools, result.write)
        self.assertEqual(permissions("coze-custom", dict(sandbox="read-only")).approval, "never")
        for invalid in (None, {}, dict(sandbox="other"), dict(sandbox="read-only", approval="auto"),
                        dict(sandbox="read-only", terminal=True), dict(sandbox="workspace-write", eda=False),
                        dict(sandbox="danger-full-access", write=True, terminal=True, eda=True), dict(write=True, terminal=True, eda=True, full=True),
                        dict(write=1, terminal=False, eda=False), dict(write=False, terminal=True, eda=False),
                        dict(write=False, terminal=False, eda=True)):
            with self.assertRaises(ValueError):
                permissions("coze-custom", invalid)
        with self.assertRaises(ValueError):
            permissions("coze-mini", dict(write=True, terminal=True, eda=True))

    def test_existing_custom_graphs_keep_tool_restrictions(self):
        for terminal in (False, True):
            for desktop in (False, True):
                old = dict(write=True, terminal=terminal, eda=desktop)
                for updated in (old, dict(old, approval="ask")):
                    policy = permissions("coze-custom", updated)
                    self.assertEqual(policy.sandbox, "workspace-write")
                    self.assertEqual(policy.terminal, terminal)
                    self.assertEqual(policy.native_tools, desktop)

    def test_windows_additional_writable_roots(self):
        root = str(self.work)
        opts = dict(sandbox="workspace-write", allow=["write"], additionalWritableRoots=[root, root.upper()])
        policy = permissions("coze-custom", opts)
        self.assertEqual(len(policy.roots), 1)
        self.assertEqual(Path(physical_root(root)), self.work)
        for bad in ("C:\\", "D:\\data\\..", "C:\\work\\file:stream", r"\\host\share", "D:\\AUX", "D:\\path.",
                    r"D:\data\\folder", "..\\etc", "/tmp"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                windows_root(bad)
        with self.assertRaises(ValueError):
            physical_root(str(self.root / "missing"))
        for mode in ("read-only", "danger-full-access"):
            with self.assertRaises(ValueError):
                permissions("coze-custom", dict(opts, sandbox=mode))

    def test_untrusted_permission_overrides_are_rejected(self):
        minimal = dict(sandbox="read-only", allow=[])
        for fields in (dict(allow=["bash"]), dict(allow=["mcp__hidden__run"]), dict(allow=["read", {}]),
                       dict(disableTools="false"), dict(additionalWritableRoots="D:\\tmp"), dict(maxDepth=17),
                       dict(maxActiveSubagents=False), dict(approval="blocked"), dict(nativeRun=1),
                       dict(maxConcurrentJobsPerOwner=65), dict(write=False), dict(executable="app"),
                       dict(mcp={"other": ["run"]}), dict(mcp={DESKTOP: ["other"]})):
            with self.subTest(keys=fields.keys()), self.assertRaises(ValueError):
                permissions("coze-custom", dict(minimal, **fields), servers={})
        self.assertFalse(permissions("coze-custom", minimal).names)

    def test_blocked_denies_every_tool_despite_saved_grants(self):
        opts = dict(sandbox="danger-full-access", allow=sorted(TOOLS), nativeRun=True, skillScripts=True,
                    mcp={DESKTOP: [DESKTOP_TOOL]}, approval="ask", disableTools=True)
        path = create_profile(self.root / "home", "coze-custom", "deepseek-v4-flash", allow_web=True, custom=opts)
        entries = json.loads((path / "cordis.patch.yml").read_text())
        self.assertFalse(any("insert" in e for e in entries))
        rows = {e["id"]: e for e in entries}
        self.assertEqual(rows["tool-registry-native"]["config"]["allow"], [])
        self.assertTrue(all(rows[plugin].get("disabled") for plugin in
                           ("tool-pwsh", "tool-web", "tool-skill", "tool-agent-team", "tool-jobs", "tool-workflow")))
        self.assertTrue(permissions("coze-custom", opts).blocked)

    def test_skill_and_job_dependencies(self):
        flags = dict(sandbox="workspace-write", skillScripts=True, nativeRun=True, mcp={DESKTOP: [DESKTOP_TOOL]},
                     enableRunInBackground=True, promoteOnTimeout=True)
        off = permissions("coze-custom", dict(flags, allow=["workflow", "subagent_fork", "send_message"]))
        self.assertFalse(off.names or off.native_tools or off.scripts or off.background or off.promote)
        minimal = dict(flags, allow=["skill", "read"])
        self.assertTrue(permissions("coze-custom", minimal).native_tools)
        self.assertFalse(permissions("coze-custom", dict(minimal, mcp={})).native_tools)
        self.assertFalse(permissions("coze-custom", dict(minimal, nativeRun=False)).native_tools)
        ro = permissions("coze-custom", dict(minimal, sandbox="read-only", allow=["skill", "write", "pwsh"]))
        self.assertEqual(ro.names, {"skill", "pwsh"})
        self.assertFalse(ro.scripts or ro.native_tools)
        full = dict(flags, allow=sorted(TOOLS), maxDepth=3, maxActiveSubagents=4, maxConcurrentJobsPerOwner=5)
        path = create_profile(self.root / "home", "coze-custom", "deepseek-v4-flash", custom=full)
        rows = {e["id"]: e.get("config", {}) for e in json.loads((path / "cordis.patch.yml").read_text())}
        self.assertTrue(rows["tool-pwsh"]["promoteOnTimeout"])
        self.assertTrue(rows["tool-workflow"]["enableRunInBackground"])
        self.assertEqual(rows["subagent"], {"maxActiveSubagents": 4, "maxDepth": 3})
        self.assertEqual(rows["jobs"]["maxConcurrentJobsPerOwner"], 5)
        self.assertNotIn("mcp__chipflow_eda__run_eda", rows["tool-registry-native"]["allow"])

    def test_only_project_server_names_and_tools_reach_the_card(self):
        path = self.root / "manifest.json"
        config = {"transport": "streamable-http", "url": "https://private.example/mcp",
                  "headers": {"Authorization": "private-token"}, "tools": ["list", "describe"]}
        path.write_text(json.dumps({"servers": {"docs": config}}))
        servers = project_servers(path)
        with patch("dsh_profiles.project_servers", return_value=servers):
            card = capabilities()
            self.assertNotIn("private", json.dumps(card))
            self.assertIn(dict(id="docs", tools=config["tools"]), card["dshMcp"])
            opts = dict(sandbox="read-only", allow=["read"], mcp={"docs": ["list"]})
            folder = create_profile(self.job / "home", "coze-custom", "deepseek-v4-flash", custom=opts)
        rows = json.loads((folder / "cordis.patch.yml").read_text())
        registered = next(e["config"]["allow"] for e in rows if e.get("id") == "tool-registry-native")
        self.assertEqual(registered, ["read", "mcp__docs__list"])
        self.assertEqual(len(tool_name("x" * 32, "m" * 48)), 64)
        for bad in [dict(config, url="http://insecure.example"), dict(config, tools=["a b"]),
                    dict(config, tools=["list", "list"]), dict(config, command="start")]:
            path.write_text(json.dumps({"servers": {"docs": bad}}))
            with self.assertRaises(ValueError):
                project_servers(path)

    def test_system_reasoning_and_web_are_independent(self):
        for i, name in enumerate(PROFILES):
            custom = dict(sandbox="read-only", approval="never") if name == "coze-custom" else None
            for web in (False, True):
                text = '中文 "role"\\n---\\nnot a plugin'
                path = create_profile(self.job / str(web), name, "deepseek-v4-flash", custom=custom,
                                      effort=EFFORTS[i], system_prompt=text, allow_web=web)
                entries = {x["id"]: x for x in json.loads((path / "cordis.patch.yml").read_text())}
                self.assertEqual(entries["system-prompt"]["config"]["personaPrefix"], text)
                self.assertEqual(entries["llm-deepseek"]["config"]["reasoningEffort"], EFFORTS[i])
                self.assertEqual("tool-web" not in entries, web)
                self.assertEqual(entries["web-search-deepseek"]["config"]["baseURL"], "http://127.0.0.1:19096/v1")
        for kw in (dict(effort="medium"), dict(allow_web="false"), dict(system_prompt="x"*65537)):
            with self.assertRaises(ValueError):
                create_profile(self.job, DEFAULT, "deepseek-v4-flash", **kw)

    def test_desktop_paths_only_for_eda_adapter(self):
        bridge = self.job / "bridge"
        bridge.mkdir()
        (bridge / "job.json").write_text("{}")
        with patch.dict(os.environ, {"USERPROFILE": "desktop", "DSH_HOME": "private",
                                    "DEEPSEEK_API_KEY": "private", "APPDATA": "roaming"}):
            tool = eda_config(self.work)
            dsh = windows_env(self.root, self.job / "home")
        self.assertEqual(tool["transport"], "stdio")
        self.assertEqual(tool["env"]["USERPROFILE"], "desktop")
        self.assertEqual(tool["env"]["APPDATA"], "roaming")
        self.assertNotIn("private", json.dumps(tool))
        self.assertNotEqual(dsh["USERPROFILE"], "desktop")
        self.assertEqual(Path(tool["args"][-1]), bridge / "job.json")
        for name in ("coze-mini", "coze-custom"):
            with self.assertRaises(ValueError):
                custom = dict(write=True, terminal=True, eda=False) if name == "coze-custom" else None
                create_profile(self.job / "home", name, "deepseek-v4-flash", tool, custom=custom)
        path = create_profile(self.job / "home", "coze-custom", "deepseek-v4-flash", tool,
                              custom=dict(sandbox="workspace-write", approval="never"))
        entries = json.loads((path / "cordis.patch.yml").read_text())
        self.assertEqual([x["config"] for e in entries for x in e.get("insert", [])],
                         [dict(tool, toolLoading="eager", expandTemplates=False)])


if __name__ == "__main__":
    unittest.main()
