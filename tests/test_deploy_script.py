"""deploy/gcp.sh against a fake `gcloud` on PATH (records its arguments and stdin; never touches the cloud).

Checks the secret handling: UPDATE_SECRETS=1 adds a new version from the environment / .env, values never show up in
the output, the gcloud arguments or a `bash -x` trace, and the SECRET_PREFIX test hook only works with PRINT_ONLY=1.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "gcp.sh"
VALUES = {"GEMINI_API_KEY": "fake-gemini-5a1c", "ESPRESSO_API_KEY": "fake-espresso-77de",
          "VONAGE_API_KEY": "fake-vonage-k-0b2f", "VONAGE_API_SECRET": "fake-vonage-s-93aa",
          "GRADIUM_API_KEY": "fake-gradium-4e61", "TAVILY_API_KEY": "fake-tavily-c08d"}
FAKE = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_LOG"
case "$*" in
  *"secrets versions add"*|*"secrets create"*) { printf 'STDIN %s=' "$*"; cat; printf '\n'; } >> "$FAKE_STDIN" ;;
  *"secrets describe"*) [ -n "$FAKE_SECRETS_EXIST" ] || exit 1 ;;
  *"run services describe"*"--format json"*)
    echo '{"status":{"url":"https://wf.example.run.app"},"metadata":{"annotations":{}},'\
'"spec":{"template":{"spec":{"containers":[{"env":[{"name":"ALLOWED_HOSTS","value":"wf.example.run.app"}]}]}}}}' ;;
esac
exit 0
"""


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class DeployScript(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "gcloud").write_text(FAKE)
        (bin_dir / "gcloud").chmod(0o755)
        self.log, self.stdin = self.tmp / "log", self.tmp / "stdin"
        self.log.write_text("")
        self.stdin.write_text("")
        self.env = {**{k: v for k, v in os.environ.items() if k not in VALUES and not k.startswith(("PRINT_ONLY",
                    "UPDATE_SECRETS", "SECRET_PREFIX"))},
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_LOG": str(self.log),
                    "FAKE_STDIN": str(self.stdin), "ENV_FILE": str(self.tmp / "no.env"), "TAG": "t1", **VALUES}

    def run_script(self, trace=False, **env):
        cmd = ["bash", "-x", str(SCRIPT)] if trace else ["bash", str(SCRIPT)]
        return subprocess.run(cmd, env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def assert_no_values(self, *texts):
        for text in texts:
            for v in VALUES.values():
                self.assertNotIn(v, text)

    def test_update_secrets_adds_versions_without_leaking(self):
        r = self.run_script(trace=True, UPDATE_SECRETS="1", FAKE_SECRETS_EXIST="1")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        added = [line for line in self.stdin.read_text().splitlines() if line.startswith("STDIN")]
        self.assertEqual(len(added), 6)
        for line, (name, var) in zip(added, [("gemini-api-key", "GEMINI_API_KEY"), ("espresso-api-key", "ESPRESSO_API_KEY"),
                                             ("vonage-api-key", "VONAGE_API_KEY"), ("vonage-api-secret", "VONAGE_API_SECRET"),
                                             ("gradium-api-key", "GRADIUM_API_KEY"), ("tavily-api-key", "TAVILY_API_KEY")]):
            self.assertIn(f"secrets versions add {name} ", line)
            self.assertTrue(line.endswith("=" + VALUES[var]), line)
        self.assertIn("new version of secret tavily-api-key added", r.stdout)
        self.assert_no_values(r.stdout, r.stderr, self.log.read_text())     # bash -x trace is stderr

    def test_existing_secrets_are_left_alone_by_default(self):
        r = self.run_script(FAKE_SECRETS_EXIST="1")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(self.stdin.read_text(), "")
        self.assertIn("secret gemini-api-key exists", r.stdout)
        self.assertNotIn("versions add", self.log.read_text())

    def test_update_secrets_print_only_shows_no_values(self):
        r = self.run_script(UPDATE_SECRETS="1", PRINT_ONLY="1", FAKE_SECRETS_EXIST="1")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("+ (add a new version of secret gemini-api-key from GEMINI_API_KEY, value not shown)", r.stdout)
        self.assertEqual(self.stdin.read_text(), "")
        self.assert_no_values(r.stdout, r.stderr)

    def test_secret_prefix_needs_print_only(self):
        r = self.run_script(SECRET_PREFIX="test_")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SECRET_PREFIX", r.stderr)
        self.assertEqual(self.log.read_text(), "")                          # refused before any gcloud call
        ok = self.run_script(SECRET_PREFIX="test_", PRINT_ONLY="1")
        self.assertEqual(ok.returncode, 0, ok.stderr[-2000:])
        self.assertIn("test_gemini-api-key", ok.stdout)


class DockerImage(unittest.TestCase):
    """The image copies the Python modules one by one: a new module the server imports must be on that list, or the
    container builds fine and then dies at start (schemas.py was missed once)."""

    def test_every_local_module_the_server_imports_is_copied(self):
        import ast, re
        copied = re.search(r"^COPY (deepzoom\.py[^\n]*) \./$", (ROOT / "Dockerfile").read_text(), re.M).group(1).split()
        todo, seen = ["deepzoom"], set()
        while todo:   # follow local imports from the server's entry point
            mod = todo.pop()
            if mod in seen or not (ROOT / f"{mod}.py").exists():
                continue
            seen.add(mod)
            for n in ast.walk(ast.parse((ROOT / f"{mod}.py").read_text(encoding="utf-8"))):
                if isinstance(n, ast.Import):
                    todo += [a.name.split(".")[0] for a in n.names]
                elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                    todo.append(n.module.split(".")[0])
        self.assertEqual(sorted(f"{m}.py" for m in seen if f"{m}.py" not in copied), [])


if __name__ == "__main__":
    unittest.main()
