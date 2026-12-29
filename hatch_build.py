"""Build both native entry points for the wheel, never for a source archive."""

import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class BloodBuild(BuildHookInterface):
    def initialize(self, version, build_data):
        compiler = shutil.which("blood")
        if not compiler or subprocess.check_output(
            [compiler, "--version"], text=True
        ).split()[:2] != ["blood", "0.0.25"]:
            raise RuntimeError("Building Bloodflow requires Blood 0.0.25 on PATH")
        tag = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        if sys.platform == "darwin" and platform.machine() == "arm64":
            tag = f"macosx_{platform.mac_ver()[0].split('.')[0]}_0_arm64"
        elif tag not in ("linux_x86_64", "linux_aarch64"):
            raise RuntimeError(f"No Bloodflow build for {tag}")
        build_data.update(tag=f"py3-none-{tag}", pure_python=False)
        suffix = ".dylib" if sys.platform == "darwin" else ".so"
        # Never ship a local CPU-tuned build. Editable installs load both
        # artifacts directly from src; ordinary wheels use a clean staging area.
        self.stage = TemporaryDirectory()
        for name, args in [
            ("libbloodflow" + suffix, ["bloodflow", "--emit", "cdylib"]),
            ("bloodflow-terminal", []),
        ]:
            artifact = Path(self.stage.name) / name
            subprocess.run(
                [compiler, "build", *args, "-o", artifact],
                cwd=Path(self.root) / "blood",
                env={**os.environ, "BLOOD_CPU": "generic"},
                check=True,
            )
            if version == "editable":
                shutil.move(
                    artifact, Path(self.root) / "src" / "manim_bloodflow" / name
                )
            else:
                build_data["force_include"][str(artifact)] = f"manim_bloodflow/{name}"

    def finalize(self, version, build_data, artifact_path):
        self.stage.cleanup()
