#!/usr/bin/env python3
"""Regression checks for the explicit dotfiles deployment phases."""

import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
DEPENDENCIES = ROOT / "scripts" / "installs" / "core-dependency.sh"
GO_INSTALLER = ROOT / "scripts" / "misc" / "install_go.sh"


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.home = Path(self.tempdir.name).resolve() / "home"
        self.home.mkdir()
        self.env = os.environ.copy()
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / "custom-config"),
                "XDG_DATA_HOME": str(self.home / "custom-data"),
                "TERM": "dumb",
            }
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def run_install(self, *args, env=None):
        return subprocess.run(
            [str(INSTALL), *args],
            cwd=ROOT,
            env=env or self.env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )

    def backup_root(self):
        return self.home / ".local" / "state" / "dotfiles" / "backups"

    def backup_invocations(self):
        root = self.backup_root()
        if not root.is_dir():
            return []
        return sorted(path for path in root.iterdir() if path.is_dir())

    def backup_path(self, invocation, destination):
        return invocation / "files" / str(destination).lstrip("/")

    def assert_linked_to(self, destination, source):
        self.assertTrue(destination.is_symlink(), destination)
        self.assertEqual(os.path.realpath(destination), str(source.resolve()))

    def write_fake_stow_that_fails_after_first_real_call(self):
        real_stow = shutil.which("stow")
        self.assertIsNotNone(real_stow)
        fake_bin = Path(self.tempdir.name) / "stow-bin"
        fake_bin.mkdir()
        call_count = Path(self.tempdir.name) / "real-stow-calls"
        wrapper = fake_bin / "stow"
        wrapper.write_text(
            """#!/bin/sh
real_calls=0
if [ -f "$STOW_CALL_COUNT" ]; then
    IFS= read -r real_calls < "$STOW_CALL_COUNT"
fi
is_simulation=false
for arg in "$@"; do
    if [ "$arg" = "--no" ]; then
        is_simulation=true
    fi
done
if [ "$is_simulation" = true ]; then
    exec "$REAL_STOW" "$@"
fi
real_calls=$((real_calls + 1))
printf '%s\n' "$real_calls" > "$STOW_CALL_COUNT"
if [ "$real_calls" -eq 2 ]; then
    if [ -n "$PARTIAL_STOW_SOURCE" ] && [ -n "$PARTIAL_STOW_DESTINATION" ]; then
        mkdir -p "$(dirname "$PARTIAL_STOW_DESTINATION")"
        ln -s "$PARTIAL_STOW_SOURCE" "$PARTIAL_STOW_DESTINATION"
    fi
    exit 37
fi
exec "$REAL_STOW" "$@"
"""
        )
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        env = self.env.copy()
        env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
        env["REAL_STOW"] = real_stow
        env["STOW_CALL_COUNT"] = str(call_count)
        return env

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_clean_and_repeat_sync(self):
        first = self.run_install("sync", "nvim")
        self.assertEqual(first.returncode, 0, first.stdout)
        link = self.home / "custom-config" / "nvim" / "init.lua"
        self.assertTrue(link.is_symlink(), first.stdout)
        first_target = os.readlink(link)

        second = self.run_install("sync", "nvim")
        self.assertEqual(second.returncode, 0, second.stdout)
        self.assertEqual(os.readlink(link), first_target)
        self.assertEqual(self.backup_invocations(), [])
        self.assertFalse(self.backup_root().exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_dry_run_does_not_create_targets(self):
        result = self.run_install("sync", "--dry-run", "nvim")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.home / "custom-config").exists())
        self.assertIn("dry-run", result.stdout.lower())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_conflict_refuses_before_mutation(self):
        sentinel = self.home / ".tmux.conf"
        sentinel.write_text("keep this file\n")
        result = self.run_install("sync", "tmux", "nvim")
        self.assertFalse(self.backup_root().exists())
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(sentinel.read_text(), "keep this file\n")
        self.assertFalse((self.home / "custom-config" / "nvim").exists())
        self.assertEqual(self.backup_invocations(), [])
        self.assertIn("conflict", result.stdout.lower())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_backup_conflicts_preserves_regular_files_and_symlinks(self):
        regular_destination = self.home / ".tmux.conf"
        regular_destination.write_text("user tmux settings\n")

        original_symlink_target = self.home / "original-tmux-config"
        original_symlink_target.write_text("user tmux config\n")
        symlink_destination = self.home / "custom-config" / "tmux" / "tmux.conf"
        symlink_destination.parent.mkdir(parents=True)
        symlink_destination.symlink_to(original_symlink_target)

        result = self.run_install("sync", "--backup-conflicts", "tmux")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assert_linked_to(regular_destination, ROOT / "tmux" / ".tmux.conf")
        self.assert_linked_to(
            symlink_destination, ROOT / "tmux" / ".config" / "tmux" / "tmux.conf"
        )

        invocations = self.backup_invocations()
        self.assertEqual(len(invocations), 1)
        invocation = invocations[0]
        regular_backup = self.backup_path(invocation, regular_destination)
        symlink_backup = self.backup_path(invocation, symlink_destination)
        self.assertEqual(regular_backup.read_text(), "user tmux settings\n")
        self.assertTrue(symlink_backup.is_symlink())
        self.assertEqual(os.readlink(symlink_backup), str(original_symlink_target))
        manifests = list(invocation.glob("manifest*"))
        self.assertTrue(manifests)
        manifest = b"".join(path.read_bytes() for path in manifests)
        self.assertIn(str(regular_destination).encode(), manifest)
        self.assertIn(str(regular_backup).encode(), manifest)
        self.assertIn(str(symlink_destination).encode(), manifest)
        self.assertIn(str(symlink_backup).encode(), manifest)

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_backup_conflicts_dry_run_does_not_mutate_or_create_backups(self):
        regular_destination = self.home / ".tmux.conf"
        regular_destination.write_text("user tmux settings\n")
        original_symlink_target = self.home / "original-tmux-config"
        original_symlink_target.write_text("user tmux config\n")
        symlink_destination = self.home / "custom-config" / "tmux" / "tmux.conf"
        symlink_destination.parent.mkdir(parents=True)
        symlink_destination.symlink_to(original_symlink_target)

        result = self.run_install(
            "sync", "--backup-conflicts", "--dry-run", "tmux"
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(regular_destination.is_file())
        self.assertFalse(regular_destination.is_symlink())
        self.assertFalse(self.backup_root().exists())
        self.assertEqual(regular_destination.read_text(), "user tmux settings\n")
        self.assertTrue(symlink_destination.is_symlink())
        self.assertEqual(os.readlink(symlink_destination), str(original_symlink_target))
        self.assertEqual(self.backup_invocations(), [])

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_backup_conflicts_structural_blocker_does_not_mutate(self):
        regular_destination = self.home / ".tmux.conf"
        regular_destination.write_text("user tmux settings\n")
        blocker = self.home / "custom-config" / "tmux"
        blocker.parent.mkdir(parents=True)
        blocker.write_text("blocking path\n")

        result = self.run_install("sync", "--backup-conflicts", "tmux")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(regular_destination.read_text(), "user tmux settings\n")
        self.assertFalse(self.backup_root().exists())
        self.assertFalse(regular_destination.is_symlink())
        self.assertEqual(blocker.read_text(), "blocking path\n")
        self.assertEqual(self.backup_invocations(), [])

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_backup_root_symlink_refuses_without_touching_external_storage(self):
        regular_destination = self.home / ".tmux.conf"
        regular_destination.write_text("user tmux settings\n")
        external_root = Path(self.tempdir.name) / "external-backups"
        external_root.mkdir()
        marker = external_root / "do-not-touch"
        marker.write_text("external data\n")

        backup_root = self.home / ".local" / "state" / "dotfiles" / "backups"
        backup_root.parent.mkdir(parents=True)
        backup_root.symlink_to(external_root, target_is_directory=True)

        preview = self.run_install("sync", "--backup-conflicts", "--dry-run", "tmux")
        self.assertNotEqual(preview.returncode, 0, preview.stdout)
        self.assertFalse((self.home / "custom-config").exists())

        result = self.run_install("sync", "--backup-conflicts", "tmux")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertTrue(backup_root.is_symlink())
        self.assertEqual(os.readlink(backup_root), str(external_root))
        self.assertEqual(regular_destination.read_text(), "user tmux settings\n")
        self.assertFalse(regular_destination.is_symlink())
        self.assertEqual(marker.read_text(), "external data\n")
        self.assertEqual(sorted(path.name for path in external_root.iterdir()), ["do-not-touch"])
        self.assertFalse((self.home / "custom-config").exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_backup_failure_removes_new_target_tree(self):
        destination = self.home / ".tmux.conf"
        destination.write_text("original\n")
        env = self.write_fake_stow_that_fails_after_first_real_call()
        env["PARTIAL_STOW_SOURCE"] = str(
            ROOT / "tmux" / ".config" / "tmux" / "scripts" / "tmux-join-pane-fzf"
        )
        env["PARTIAL_STOW_DESTINATION"] = str(
            self.home / "custom-config" / "tmux" / "scripts" / "tmux-join-pane-fzf"
        )
        result = self.run_install("sync", "--backup-conflicts", "tmux", env=env)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(Path(env["STOW_CALL_COUNT"]).read_text(), "2\n", result.stdout)
        self.assertEqual(destination.read_text(), "original\n")
        self.assertFalse(destination.is_symlink())
        self.assertFalse((self.home / "custom-config").exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_partial_stow_failure_restores_backups_and_keeps_correct_links(self):
        regular_destination = self.home / ".tmux.conf"
        regular_destination.write_text("user tmux settings\n")
        correct_source = ROOT / "tmux" / ".config" / "tmux" / "tmux.conf"
        correct_link = self.home / "custom-config" / "tmux" / "tmux.conf"
        correct_link.parent.mkdir(parents=True)
        correct_link.symlink_to(os.path.relpath(correct_source, correct_link.parent))
        original_link = os.readlink(correct_link)

        partial_source = (
            ROOT / "tmux" / ".config" / "tmux" / "scripts" / "tmux-join-pane-fzf"
        )
        partial_destination = (
            self.home / "custom-config" / "tmux" / "scripts" / "tmux-join-pane-fzf"
        )
        env = self.write_fake_stow_that_fails_after_first_real_call()
        env["PARTIAL_STOW_SOURCE"] = str(partial_source)
        env["PARTIAL_STOW_DESTINATION"] = str(partial_destination)
        result = self.run_install("sync", "--backup-conflicts", "tmux", env=env)

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual((Path(env["STOW_CALL_COUNT"])).read_text(), "2\n")
        self.assertTrue(regular_destination.is_file())
        self.assertFalse(regular_destination.is_symlink())
        self.assertEqual(regular_destination.read_text(), "user tmux settings\n")
        self.assertTrue(correct_link.is_symlink())
        self.assertEqual(os.readlink(correct_link), original_link)
        self.assert_linked_to(correct_link, correct_source)
        self.assertFalse(partial_destination.exists())
        self.assertFalse(partial_destination.is_symlink())
        self.assertFalse(partial_destination.parent.exists())

    def test_backup_conflicts_is_rejected_for_dependency_phase(self):
        result = self.run_install("deps", "--backup-conflicts")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(self.backup_invocations(), [])
        self.assertFalse(self.backup_root().exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_custom_xdg_config_target(self):
        result = self.run_install("sync", "nvim")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(
            (self.home / "custom-config" / "nvim" / "init.lua").is_symlink()
        )
        self.assertFalse((self.home / ".config" / "nvim").exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_package_selection_does_not_link_unselected_packages(self):
        result = self.run_install("sync", "git")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue((self.home / "custom-config" / "git" / "config").is_symlink())
        self.assertFalse((self.home / "custom-config" / "nvim").exists())

    @unittest.skipUnless(shutil.which("stow"), "GNU Stow is not installed")
    def test_macos_vscode_target_plan(self):
        fake_bin = Path(self.tempdir.name) / "fake-bin"
        fake_bin.mkdir()
        uname = fake_bin / "uname"
        uname.write_text("#!/bin/sh\nprintf '%s\\n' Darwin\n")
        uname.chmod(uname.stat().st_mode | stat.S_IXUSR)
        env = self.env.copy()
        env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

        result = self.run_install("sync", "vscode", env=env)
        self.assertEqual(result.returncode, 0, result.stdout)
        app_support = self.home / "Library" / "Application Support"
        self.assertTrue((app_support / "Code" / "User" / "settings.json").is_symlink())
        self.assertFalse((app_support / ".config").exists())

    def test_missing_stow_fails_before_mutation(self):
        fake_bin = Path(self.tempdir.name) / "minimal-bin"
        fake_bin.mkdir()
        # Keep the script's shebang and inspection utilities available, while
        # deliberately omitting stow from PATH.
        for command in (
            "bash",
            "env",
            "uname",
            "find",
            "mkdir",
            "readlink",
            "pwd",
            "basename",
            "dirname",
        ):
            source = shutil.which(command)
            if source:
                (fake_bin / command).symlink_to(source)
        env = self.env.copy()
        env["PATH"] = str(fake_bin)
        sentinel = self.home / ".tmux.conf"
        sentinel.write_text("untouched\n")

        result = self.run_install("sync", "nvim", env=env)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(sentinel.read_text(), "untouched\n")
        self.assertIn("GNU Stow", result.stdout)

    def test_all_stops_before_sync_when_dependencies_fail(self):
        isolated = Path(self.tempdir.name) / "dotfiles"
        deps = isolated / "scripts" / "installs" / "core-dependency.sh"
        deps.parent.mkdir(parents=True)
        shutil.copy2(INSTALL, isolated / "install.sh")
        deps.write_text("#!/bin/sh\nexit 23\n")
        deps.chmod(0o755)
        result = subprocess.run(
            [str(isolated / "install.sh"), "all", "--auto-yes"],
            env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertEqual(result.returncode, 23, result.stdout)
        self.assertIn("sync was not attempted", result.stdout)
        self.assertNotIn("Preflighting", result.stdout)
        self.assertNotIn("Selected sync package", result.stdout)
        self.assertFalse((self.home / "custom-config").exists())



class GoInstallerTest(unittest.TestCase):
    def test_checksum_failure_preserves_existing_install(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            home = root / "home"
            prefix = home / ".local"
            fake_bin = root / "bin"
            payload = root / "payload" / "go" / "bin"
            fake_bin.mkdir()
            payload.mkdir(parents=True)
            for name in ("go", "gofmt"):
                path = payload / name
                path.write_text("not a real Go binary\n")
                path.chmod(0o755)

            archive = root / "go1.99.1.linux-amd64.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(payload.parent, arcname="go")
            checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
            corrupt_archive = root / "corrupt.tar.gz"
            corrupt_archive.write_bytes(archive.read_bytes() + b"corrupted\n")

            old_root = prefix / "lib" / "go1.98.0" / "bin"
            old_root.mkdir(parents=True)
            for name in ("go", "gofmt"):
                path = old_root / name
                path.write_text("old installation\n")
                path.chmod(0o755)
            (prefix / "bin").mkdir(parents=True)
            old_go_link = "../lib/go1.98.0/bin/go"
            old_gofmt_link = "../lib/go1.98.0/bin/gofmt"
            (prefix / "bin" / "go").symlink_to(old_go_link)
            (prefix / "bin" / "gofmt").symlink_to(old_gofmt_link)

            for command in (
                "bash",
                "cp",
                "env",
                "gzip",
                "ln",
                "mkdir",
                "mktemp",
                "mv",
                "readlink",
                "rm",
                "sed",
                "tar",
                "tr",
            ):
                source = shutil.which(command)
                if source is None:
                    self.fail(f"required test utility is unavailable: {command}")
                (fake_bin / command).symlink_to(source)
            for command in ("sha256sum", "shasum"):
                source = shutil.which(command)
                if source:
                    (fake_bin / command).symlink_to(source)
                    break
            uname = fake_bin / "uname"
            uname.write_text('#!/bin/sh\ncase "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac\n')
            uname.chmod(0o755)
            curl = fake_bin / "curl"
            curl.write_text(
                """#!/bin/sh
set -eu
output=
url=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --output) output=$2; shift ;;
        *) url=$1 ;;
    esac
    shift
done
case "$url" in
    https://go.dev/VERSION?m=text)
        printf '%s\\n' go1.99.1 > "$output"
        ;;
    'https://go.dev/dl/?mode=json&include=all')
        printf '{"filename":"go1.99.1.linux-amd64.tar.gz","sha256":"%s"}\\n' "$GO_CHECKSUM" > "$output"
        ;;
    https://go.dev/dl/go1.99.1.linux-amd64.tar.gz)
        cp "$CORRUPT_ARCHIVE" "$output"
        ;;
    *) exit 1 ;;
esac
"""
            )
            curl.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(home),
                    "PATH": str(fake_bin),
                    "GO_CHECKSUM": checksum,
                    "CORRUPT_ARCHIVE": str(corrupt_archive),
                }
            )
            result = subprocess.run(
                [str(GO_INSTALLER)],
                cwd=ROOT,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertEqual((prefix / "bin" / "go").readlink(), Path(old_go_link))
            self.assertEqual((prefix / "bin" / "gofmt").readlink(), Path(old_gofmt_link))
            self.assertEqual((old_root / "go").read_text(), "old installation\n")
            self.assertFalse((prefix / "lib" / "go1.99.1").exists())
            # The same upgrade must succeed with the authentic archive, so an
            # earlier parser/preflight failure cannot masquerade as protection.
            env["CORRUPT_ARCHIVE"] = str(archive)
            accepted = subprocess.run(
                [str(GO_INSTALLER)], cwd=ROOT, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
            self.assertEqual(accepted.returncode, 0, accepted.stdout)
            self.assertEqual((prefix / "bin" / "go").read_text(), "not a real Go binary\n")
            self.assertEqual((old_root / "go").read_text(), "old installation\n")


class NeovimInstallerTest(unittest.TestCase):
    def test_corrupt_upgrade_preserves_existing_install_then_accepts_valid_archive(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            prefix = root / "prefix"
            home = root / "home"
            fake_bin = root / "bin"
            fake_bin.mkdir()
            home.mkdir()

            version = "v0.12.5"
            archive_root_name = "nvim-linux-x86_64"
            payload = root / "payload" / archive_root_name
            (payload / "bin").mkdir(parents=True)
            (payload / "lib").mkdir()
            (payload / "share").mkdir()
            nvim = payload / "bin" / "nvim"
            nvim.write_text("#!/bin/sh\nprintf '%s\\n' new-neovim\n")
            nvim.chmod(0o755)
            archive = root / "nvim-linux-x86_64.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(payload, arcname=archive_root_name)
            checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
            corrupt_archive = root / "corrupt.tar.gz"
            corrupt_archive.write_bytes(archive.read_bytes() + b"corrupted\n")

            old_root = prefix / "lib" / "nvim-v0.12.4"
            old_nvim = old_root / "bin" / "nvim"
            old_nvim.parent.mkdir(parents=True)
            old_nvim.write_text("#!/bin/sh\nprintf '%s\\n' old-neovim\n")
            old_nvim.chmod(0o755)
            (old_root / "lib").mkdir()
            (old_root / "share").mkdir()
            (prefix / "bin").mkdir(parents=True)
            old_link = "../lib/nvim-v0.12.4/bin/nvim"
            (prefix / "bin" / "nvim").symlink_to(old_link)

            for command in (
                "awk",
                "bash",
                "cp",
                "env",
                "gzip",
                "ln",
                "mkdir",
                "mktemp",
                "mv",
                "readlink",
                "rm",
                "sed",
                "tar",
                "tr",
            ):
                source = shutil.which(command)
                if source is None:
                    self.fail(f"required test utility is unavailable: {command}")
                (fake_bin / command).symlink_to(source)

            for command in ("sha256sum", "shasum"):
                source = shutil.which(command)
                if source:
                    (fake_bin / command).symlink_to(source)
                    break
            else:
                self.fail("required checksum utility is unavailable")

            uname = fake_bin / "uname"
            uname.write_text(
                '#!/bin/sh\ncase "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac\n'
            )
            uname.chmod(0o755)
            curl = fake_bin / "curl"
            curl.write_text(
                """#!/bin/sh
set -eu
output=
url=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --output) output=$2; shift ;;
        *) url=$1 ;;
    esac
    shift
done
case "$url" in
    https://github.com/neovim/neovim/releases/expanded_assets/v0.12.5)
        printf '%s\n' \
            '<li><a href="/neovim/neovim/releases/download/v0.12.5/nvim-linux-arm64.tar.gz">' \
            '<span>nvim-linux-arm64.tar.gz</span>' \
            '<span>sha256:0000000000000000000000000000000000000000000000000000000000000000</span>' \
            '<li><a href="/neovim/neovim/releases/download/v0.12.5/nvim-linux-x86_64.tar.gz">' \
            '<span>nvim-linux-x86_64.tar.gz</span>' \
            "<span>sha256:$NEOVIM_CHECKSUM</span>" \
            '<li><a href="/neovim/neovim/releases/download/v0.12.5/nvim-linux-x86_64.appimage">' \
            '<span>nvim-linux-x86_64.appimage</span>' \
            '<span>sha256:1111111111111111111111111111111111111111111111111111111111111111</span>' \
            > "$output"
        ;;
    https://github.com/neovim/neovim/releases/download/v0.12.5/nvim-linux-x86_64.tar.gz)
        cp "$ARCHIVE_TO_SERVE" "$output"
        ;;
    *) exit 1 ;;
esac
"""
            )
            curl.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(home),
                    "PATH": str(fake_bin),
                    "NEOVIM_CHECKSUM": checksum,
                    "ARCHIVE_TO_SERVE": str(corrupt_archive),
                }
            )
            installer = ROOT / "scripts" / "misc" / "install_neovim.sh"
            result = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertEqual((prefix / "bin" / "nvim").readlink(), Path(old_link))
            old_consumer = subprocess.run(
                [str(prefix / "bin" / "nvim"), "--version"],
                text=True,
                stdout=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(old_consumer.returncode, 0, old_consumer.stdout)
            self.assertEqual(old_consumer.stdout, "old-neovim\n")
            self.assertFalse((prefix / "lib" / f"nvim-{version}").exists())
            collision_root = prefix / "lib" / f"nvim-{version}"
            collision_sentinel = collision_root / "sentinel"
            collision_root.mkdir(parents=True)
            collision_sentinel.write_text("do not overwrite\n")
            env["ARCHIVE_TO_SERVE"] = str(archive)
            collision = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(collision.returncode, 0, collision.stdout)
            self.assertEqual(collision_sentinel.read_text(), "do not overwrite\n")
            self.assertEqual((prefix / "bin" / "nvim").readlink(), Path(old_link))
            shutil.rmtree(collision_root)



            env["ARCHIVE_TO_SERVE"] = str(archive)
            accepted = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(accepted.returncode, 0, accepted.stdout)
            new_root = prefix / "lib" / f"nvim-{version}"
            self.assertTrue((new_root / "bin" / "nvim").is_file())
            self.assertTrue((new_root / "lib").is_dir())
            self.assertTrue((new_root / "share").is_dir())
            self.assertEqual(
                (prefix / "bin" / "nvim").readlink(),
                Path(f"../lib/nvim-{version}/bin/nvim"),
            )
            consumer = subprocess.run(
                [str(prefix / "bin" / "nvim"), "--version"],
                text=True,
                stdout=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(consumer.returncode, 0, consumer.stdout)
            self.assertEqual(consumer.stdout, "new-neovim\n")
            self.assertEqual(old_nvim.read_text(), "#!/bin/sh\nprintf '%s\\n' old-neovim\n")

            repeated = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stdout)
            self.assertEqual(
                (prefix / "bin" / "nvim").readlink(),
                Path(f"../lib/nvim-{version}/bin/nvim"),
            )

class UvInstallerTest(unittest.TestCase):
    def test_corrupt_upgrade_preserves_existing_install_then_accepts_valid_archive(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            prefix = root / "prefix"
            home = root / "home"
            fake_bin = root / "bin"
            fake_bin.mkdir()
            home.mkdir()

            version = "0.8.17"
            archive_root_name = "uv-x86_64-unknown-linux-gnu"
            payload = root / "payload" / archive_root_name
            payload.mkdir(parents=True)
            for name, output in (("uv", "new-uv"), ("uvx", "new-uvx")):
                path = payload / name
                path.write_text(f"#!/bin/sh\nprintf '%s\\n' {output}\n")
                path.chmod(0o755)
            archive_name = f"{archive_root_name}.tar.gz"
            archive = root / archive_name
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(payload, arcname=archive_root_name)
            checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
            corrupt_archive = root / "corrupt.tar.gz"
            corrupt_archive.write_bytes(archive.read_bytes() + b"corrupted\n")

            old_root = prefix / "lib" / "uv-0.8.16"
            old_root.mkdir(parents=True)
            for name in ("uv", "uvx"):
                path = old_root / name
                path.write_text(f"#!/bin/sh\nprintf '%s\\n' old-{name}\n")
                path.chmod(0o755)
            (prefix / "bin").mkdir(parents=True)
            old_links = {
                name: f"../lib/uv-0.8.16/{name}" for name in ("uv", "uvx")
            }
            for name, target in old_links.items():
                (prefix / "bin" / name).symlink_to(target)

            for command in (
                "bash",
                "chmod",
                "cp",
                "env",
                "gzip",
                "ln",
                "mkdir",
                "mktemp",
                "mv",
                "readlink",
                "rm",
                "sed",
                "tar",
                "tr",
            ):
                source = shutil.which(command)
                if source is None:
                    self.fail(f"required test utility is unavailable: {command}")
                (fake_bin / command).symlink_to(source)

            for command in ("sha256sum", "shasum"):
                source = shutil.which(command)
                if source:
                    (fake_bin / command).symlink_to(source)
                    break
            else:
                self.fail("required checksum utility is unavailable")

            uname = fake_bin / "uname"
            uname.write_text(
                '#!/bin/sh\ncase "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac\n'
            )
            uname.chmod(0o755)
            curl = fake_bin / "curl"
            curl.write_text(
                f"""#!/bin/sh
set -eu
output=
url=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --output) output=$2; shift ;;
        *) url=$1 ;;
    esac
    shift
done
case "$url" in
    https://releases.astral.sh/github/uv/releases/download/{version}/{archive_name}.sha256)
        printf '%s  %s\\n' "$UV_CHECKSUM" "{archive_name}" > "$output"
        ;;
    https://releases.astral.sh/github/uv/releases/download/{version}/{archive_name})
        cp "$ARCHIVE_TO_SERVE" "$output"
        ;;
    *) exit 1 ;;
esac
"""
            )
            curl.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(home),
                    "PATH": str(fake_bin),
                    "UV_CHECKSUM": checksum,
                    "ARCHIVE_TO_SERVE": str(corrupt_archive),
                }
            )
            installer = ROOT / "scripts" / "misc" / "install_uv.sh"
            result = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout)
            for name, target in old_links.items():
                link = prefix / "bin" / name
                self.assertEqual(link.readlink(), Path(target))
                old_consumer = subprocess.run(
                    [str(link), "--version"],
                    text=True,
                    stdout=subprocess.PIPE,
                    check=False,
                )
                self.assertEqual(old_consumer.returncode, 0, old_consumer.stdout)
                self.assertEqual(old_consumer.stdout, f"old-{name}\n")
            self.assertFalse((prefix / "lib" / f"uv-{version}").exists())
            collision_root = prefix / "lib" / f"uv-{version}"
            collision_sentinel = collision_root / "sentinel"
            collision_root.mkdir(parents=True)
            collision_sentinel.write_text("do not overwrite\n")
            env["ARCHIVE_TO_SERVE"] = str(archive)
            collision = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(collision.returncode, 0, collision.stdout)
            self.assertEqual(collision_sentinel.read_text(), "do not overwrite\n")
            for name, target in old_links.items():
                self.assertEqual((prefix / "bin" / name).readlink(), Path(target))
            shutil.rmtree(collision_root)


            env["ARCHIVE_TO_SERVE"] = str(archive)
            accepted = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(accepted.returncode, 0, accepted.stdout)
            new_root = prefix / "lib" / f"uv-{version}"
            self.assertTrue((new_root / "uv").is_file())
            self.assertTrue((new_root / "uvx").is_file())
            for name in ("uv", "uvx"):
                self.assertEqual(
                    (prefix / "bin" / name).readlink(),
                    Path(f"../lib/uv-{version}/{name}"),
                )
            consumer = subprocess.run(
                [str(prefix / "bin" / "uv"), "--version"],
                text=True,
                stdout=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(consumer.returncode, 0, consumer.stdout)
            self.assertEqual(consumer.stdout, "new-uv\n")
            for name in ("uv", "uvx"):
                self.assertEqual(
                    (old_root / name).read_text(),
                    f"#!/bin/sh\nprintf '%s\\n' old-{name}\n",
                )

            repeated = subprocess.run(
                [str(installer), "--prefix", str(prefix), "--version", version],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stdout)
            for name in ("uv", "uvx"):
                self.assertEqual(
                    (prefix / "bin" / name).readlink(),
                    Path(f"../lib/uv-{version}/{name}"),
                )




class TreeSitterInstallerTest(unittest.TestCase):
    def test_existing_release_requires_managed_link_without_deleting_content(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            prefix = root / "prefix"
            release = prefix / "lib" / "tree-sitter-v0.27.0"
            release.mkdir(parents=True)
            sentinel = release / "keep"
            sentinel.write_text("existing content\n")
            fake_bin = root / "bin"
            fake_bin.mkdir()
            curl = fake_bin / "curl"
            curl.write_text("#!/bin/sh\nexit 99\n")
            curl.chmod(0o755)
            env = dict(os.environ, HOME=str(root), PATH=f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
            argv = [
                str(ROOT / "scripts" / "misc" / "install_tree_sitter.sh"),
                "--prefix", str(prefix), "--version", "0.27.0",
            ]
            rejected = subprocess.run(
                argv, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            self.assertNotEqual(rejected.returncode, 0, rejected.stdout)
            self.assertEqual(sentinel.read_text(), "existing content\n")

            (release / "bin").mkdir()
            binary = release / "bin" / "tree-sitter"
            binary.write_text("#!/bin/sh\necho 'tree-sitter 0.26.0'\n")
            binary.chmod(0o755)
            (prefix / "bin").mkdir()
            link = prefix / "bin" / "tree-sitter"
            target = "../lib/tree-sitter-v0.27.0/bin/tree-sitter"
            link.symlink_to(target)
            mismatched = subprocess.run(
                argv, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            self.assertNotEqual(mismatched.returncode, 0, mismatched.stdout)
            self.assertEqual(sentinel.read_text(), "existing content\n")
            binary.write_text("#!/bin/sh\necho 'tree-sitter 0.27.0'\n")
            repeated = subprocess.run(
                argv, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stdout)
            self.assertEqual(link.readlink(), Path(target))
            self.assertEqual(sentinel.read_text(), "existing content\n")


class DependencyAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.fake_bin = self.root / "bin"
        self.fake_bin.mkdir()
        self.log = self.root / "calls.log"
        self.env = os.environ.copy()
        self.env.update(
            {
                "HOME": str(self.root / "home"),
                "XDG_DATA_HOME": str(self.root / "data"),
                "PATH": str(self.fake_bin),
                "DOTFILES_OS": "Linux",
                "DOTFILES_DISTRO": "arch",
                "AUTO_YES": "1",
            }
        )
        # Keep the installer shell and the local-build failure path usable
        # without allowing ambient dependency commands to satisfy requests.
        for command in ("bash", "chmod", "cp", "make", "mkdir", "mktemp", "rm", "touch"):
            source = shutil.which(command)
            if source is None:
                self.fail(f"required test utility is unavailable: {command}")
            (self.fake_bin / command).symlink_to(source)
        self.build_tmp = self.root / "tmp"
        self.build_tmp.mkdir()
        self.env["TMPDIR"] = str(self.build_tmp)
        Path(self.env["HOME"]).mkdir()
        self.write_executable("id", "#!/bin/sh\necho 1000\n")

    def tearDown(self):
        self.tempdir.cleanup()

    def write_executable(self, name, content):
        path = self.fake_bin / name
        if path.is_symlink():
            path.unlink()
        path.write_text(content)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def run_deps(self, *args):
        return subprocess.run(
            [str(DEPENDENCIES), *args],
            cwd=ROOT,
            env=self.env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )

    def fake_macos_source_commands(self):
        self.env.update(
            {
                "DOTFILES_OS": "Darwin",
                "CALL_LOG": str(self.log),
                "FAKE_BIN": str(self.fake_bin),
            }
        )
        self.write_executable(
            "sudo", '#!/bin/sh\necho sudo >> "$CALL_LOG"\nexit 99\n'
        )
        self.write_executable(
            "brew", '#!/bin/sh\necho brew >> "$CALL_LOG"\nexit 98\n'
        )
        self.write_executable("gawk", "#!/bin/sh\nexit 0\n")
        self.write_executable(
            "git",
            """#!/bin/sh
echo git >> "$CALL_LOG"
if [ "$1" = -C ]; then
    cd "$2" || exit 1
    shift 2
fi
case "$1" in
    init|remote|fetch) ;;
    checkout)
        for revision in "$@"; do :; done
        printf '%s\\n' "$revision" > .fake-revision
        ;;
    rev-parse)
        read -r revision < .fake-revision || exit 1
        printf '%s\\n' "$revision"
        ;;
    submodule)
        mkdir -p contrib
        touch contrib/.fake-checkout
        ;;
    *) exit 90 ;;
esac
""",
        )
        self.write_executable(
            "make",
            """#!/bin/sh
if [ "$1" = --version ]; then
    printf '%s\\n' 'GNU Make 4.4'
    exit 0
fi
echo make >> "$CALL_LOG"
[ "${FAKE_BUILD_STATUS:-0}" -eq 0 ] || exit "$FAKE_BUILD_STATUS"
[ -f contrib/.fake-checkout ] || exit 91
prefix="$HOME/.local"
insdir=
install=false
for arg in "$@"; do
    case "$arg" in
        install) install=true ;;
        PREFIX=*) prefix=${arg#PREFIX=} ;;
        INSDIR=*) insdir=${arg#INSDIR=} ;;
    esac
done
[ "$install" = true ] || exit 92
target=${insdir:-$prefix/share/blesh}
mkdir -p "$target" || exit 1
printf '%s\\n' '# fake ble.sh' > "$target/ble.sh"
""",
        )

    def fake_brew_install(self):
        self.write_executable(
            "brew",
            """#!/bin/sh
echo brew >> "$CALL_LOG"
[ "$1" = install ] || exit 93
shift
[ "$#" -gt 0 ] || exit 94
for package in "$@"; do
    case "$package" in
        git-lfs)
            if [ "${FAKE_BREW_SKIP_INSTALL:-0}" != 1 ]; then
                printf '#!/bin/sh\\nexit 0\\n' > "$FAKE_BIN/git-lfs"
                chmod +x "$FAKE_BIN/git-lfs"
            fi
            ;;
        *) exit 95 ;;
    esac
done
""",
        )

    def assert_source_only_install(self, *options):
        result = self.run_deps("--auto-yes", *options, "blesh")
        self.assertEqual(result.returncode, 0, result.stdout)
        data_home = Path(
            self.env.get("XDG_DATA_HOME", Path(self.env["HOME"]) / ".local/share")
        )
        self.assertTrue((data_home / "blesh/ble.sh").is_file(), result.stdout)
        calls = self.log.read_text().splitlines()
        self.assertNotIn("sudo", calls)
        self.assertNotIn("brew", calls)

    def test_macos_blesh_default_installs_without_brew_or_sudo(self):
        self.fake_macos_source_commands()
        self.env.pop("XDG_DATA_HOME")
        self.assert_source_only_install()

    def test_macos_blesh_no_sudo_honors_custom_data_home(self):
        self.fake_macos_source_commands()
        self.env["XDG_DATA_HOME"] = str(self.root / "custom data")
        self.assert_source_only_install("--no-sudo")
        self.assertFalse((Path(self.env["HOME"]) / ".local/share/blesh").exists())

    def test_macos_mixed_request_installs_brew_and_source_tools(self):
        self.fake_macos_source_commands()
        self.fake_brew_install()
        result = self.run_deps("--auto-yes", "--no-sudo", "blesh", "git-lfs")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue((Path(self.env["XDG_DATA_HOME"]) / "blesh/ble.sh").is_file())
        self.assertTrue(os.access(self.fake_bin / "git-lfs", os.X_OK))
        self.assertNotIn("sudo", self.log.read_text().splitlines())

    def test_macos_missing_brew_prevents_source_mutation(self):
        self.fake_macos_source_commands()
        (self.fake_bin / "brew").unlink()
        result = self.run_deps("--auto-yes", "blesh", "git-lfs")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("brew", result.stdout.lower())
        self.assertFalse(self.log.exists(), result.stdout)
        self.assertFalse((Path(self.env["HOME"]) / ".local").exists())
        self.assertFalse(Path(self.env["XDG_DATA_HOME"]).exists())
        self.assertEqual(list(self.build_tmp.iterdir()), [])

    def test_macos_missing_gawk_fails_before_fetch_or_build(self):
        self.fake_macos_source_commands()
        (self.fake_bin / "gawk").unlink()
        result = self.run_deps("--auto-yes", "blesh")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("gawk", result.stdout.lower())
        self.assertFalse(self.log.exists(), result.stdout)
        self.assertFalse((Path(self.env["HOME"]) / ".local").exists())
        self.assertFalse(Path(self.env["XDG_DATA_HOME"]).exists())
        self.assertEqual(list(self.build_tmp.iterdir()), [])

    def test_macos_blesh_build_failure_propagates_status(self):
        self.fake_macos_source_commands()
        self.env["FAKE_BUILD_STATUS"] = "31"
        result = self.run_deps("--auto-yes", "blesh")
        self.assertEqual(result.returncode, 31, result.stdout)
        self.assertFalse((Path(self.env["XDG_DATA_HOME"]) / "blesh/ble.sh").exists())
        calls = self.log.read_text().splitlines()
        self.assertIn("make", calls)
        self.assertNotIn("sudo", calls)
        self.assertNotIn("brew", calls)

    def test_macos_mixed_request_verifies_manager_installed_tool(self):
        self.fake_macos_source_commands()
        self.fake_brew_install()
        self.env["FAKE_BREW_SKIP_INSTALL"] = "1"
        result = self.run_deps("--auto-yes", "blesh", "git-lfs")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertTrue((Path(self.env["XDG_DATA_HOME"]) / "blesh/ble.sh").is_file())
        self.assertFalse((self.fake_bin / "git-lfs").exists())
        self.assertIn("git-lfs", result.stdout)

    def test_manager_receives_separate_canonical_arguments(self):
        self.write_executable(
            "sudo",
            '#!/bin/sh\nprintf \'sudo\' >> "$CALL_LOG"\nfor arg in "$@"; do printf \'<%s>\' "$arg" >> "$CALL_LOG"; done; printf \'\\n\' >> "$CALL_LOG"\nexec "$@"\n',
        )
        self.write_executable(
            "pacman",
            '#!/bin/sh\nprintf \'pacman\' >> "$CALL_LOG"\nfor arg in "$@"; do printf \'<%s>\' "$arg" >> "$CALL_LOG"; done; printf \'\\n\' >> "$CALL_LOG"\ntouch "$FAKE_BIN/git-lfs" "$FAKE_BIN/node"\nchmod +x "$FAKE_BIN/git-lfs" "$FAKE_BIN/node"\n',
        )
        self.env.update({"CALL_LOG": str(self.log), "FAKE_BIN": str(self.fake_bin)})

        result = self.run_deps("--auto-yes", "git-lfs", "node")
        self.assertEqual(result.returncode, 0, result.stdout)
        calls = self.log.read_text()
        self.assertIn("<git-lfs><nodejs>", calls)
        self.assertNotIn("<git-lfs nodejs>", calls)

    def test_debian_package_names_and_root_without_sudo(self):
        self.env.update({
            "DOTFILES_DISTRO": "debian",
            "CALL_LOG": str(self.log),
            "FAKE_BIN": str(self.fake_bin),
        })
        self.write_executable("id", "#!/bin/sh\necho 0\n")
        self.write_executable(
            "apt-cache",
            '#!/bin/sh\ncase "$2" in golang-go|tealdeer) echo "Package: $2" ;; *) exit 1 ;; esac\n',
        )
        self.write_executable(
            "apt-get",
            '#!/bin/sh\nprintf \'<%s>\' "$@" > "$CALL_LOG"\ntouch "$FAKE_BIN/go" "$FAKE_BIN/tldr"\nchmod +x "$FAKE_BIN/go" "$FAKE_BIN/tldr"\n',
        )
        result = self.run_deps("--auto-yes", "go", "tldr")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.log.read_text(), "<install><-y><golang-go><tealdeer>")

    def test_non_root_without_sudo_refuses_native_install(self):
        self.write_executable("pacman", "#!/bin/sh\nexit 99\n")
        result = self.run_deps("--auto-yes", "git-lfs")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("sudo is required", result.stdout)

    def test_root_manager_failure_propagates_status(self):
        self.write_executable("id", "#!/bin/sh\necho 0\n")
        self.write_executable("pacman", "#!/bin/sh\nexit 23\n")
        result = self.run_deps("--auto-yes", "git-lfs")
        self.assertEqual(result.returncode, 23, result.stdout)

    def test_root_no_sudo_keeps_local_recipe_semantics(self):
        self.write_executable("id", "#!/bin/sh\necho 0\n")
        self.write_executable("pacman", "#!/bin/sh\nexit 99\n")
        result = self.run_deps("--no-sudo", "--auto-yes", "git-lfs")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("No supported deterministic local recipe", result.stdout)

    def test_editor_request_requires_compatible_editor_and_parser_cli(self):
        for editor, parser, supported in (
            ("0.12.0", "0.26.1", True),
            ("0.11.9", "0.26.1", False),
            ("0.12.0", "0.26.0", False),
        ):
            with self.subTest(editor=editor, parser=parser):
                self.write_executable("nvim", f"#!/bin/sh\necho 'NVIM v{editor}'\n")
                self.write_executable("tree-sitter", f"#!/bin/sh\necho 'tree-sitter {parser}'\n")
                result = self.run_deps("--auto-yes", "neovim")
                if supported:
                    self.assertEqual(result.returncode, 0, result.stdout)
                else:
                    # This minimal host cannot install replacements. It must
                    # not report success for an editor/CLI below the floor.
                    self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_no_sudo_never_invokes_sudo_and_reports_unsupported(self):
        self.write_executable(
            "sudo", '#!/bin/sh\necho invoked >> "$CALL_LOG"\nexit 99\n'
        )
        self.env["CALL_LOG"] = str(self.log)
        result = self.run_deps("--no-sudo", "--auto-yes", "git-lfs")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(self.log.exists())
        self.assertIn("git-lfs", result.stdout)

    def test_missing_native_manager_refuses_before_local_install(self):
        result = self.run_deps("--auto-yes", "uv", "git-lfs")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((Path(self.env["HOME"]) / ".local").exists())

    def test_package_manager_failure_propagates_status(self):
        self.write_executable("sudo", '#!/bin/sh\nexec "$@"\n')
        self.write_executable("pacman", "#!/bin/sh\nexit 23\n")
        result = self.run_deps("--auto-yes", "git-lfs")
        self.assertEqual(result.returncode, 23, result.stdout)

    def test_local_fetch_failure_propagates_status(self):
        self.write_executable(
            "sudo", '#!/bin/sh\necho invoked >> "$CALL_LOG"\nexit 99\n'
        )
        self.write_executable("git", "#!/bin/sh\nexit 17\n")
        self.write_executable("gawk", "#!/bin/sh\nexit 0\n")
        self.env["CALL_LOG"] = str(self.log)
        result = self.run_deps("--no-sudo", "--auto-yes", "blesh")
        self.assertEqual(result.returncode, 17, result.stdout)
        self.assertFalse(self.log.exists())

    def test_stale_managed_fzf_refuses_repair_without_build_prerequisite(self):
        managed_bin = Path(self.env["HOME"]) / ".local" / "bin" / "fzf"
        managed_bin.parent.mkdir(parents=True)
        old_binary = "#!/bin/sh\nprintf '0.74.0 (6765f464)\\n'\n"
        managed_bin.write_text(old_binary)
        managed_bin.chmod(0o755)
        old_mode = stat.S_IMODE(managed_bin.stat().st_mode)

        result = self.run_deps("--no-sudo", "--auto-yes", "fzf")

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(managed_bin.read_text(), old_binary)
        self.assertEqual(stat.S_IMODE(managed_bin.stat().st_mode), old_mode)
        self.assertFalse(
            (Path(self.env["HOME"]) / ".local" / "share" / "fzf" / "shell").exists()
        )

    def test_external_fzf_without_integration_scripts_remains_accepted(self):
        self.write_executable("fzf", "#!/bin/sh\nprintf 'external fzf\\n'\n")

        result = self.run_deps("--no-sudo", "--auto-yes", "fzf")

        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse((Path(self.env["HOME"]) / ".local" / "bin" / "fzf").exists())


if __name__ == "__main__":
    unittest.main()
