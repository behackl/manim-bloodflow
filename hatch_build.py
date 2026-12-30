"""Build the native renderer for the wheel, never for a source archive."""

import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

MINIMUM_BLOOD = (0, 0, 25)


class BloodBuild(BuildHookInterface):
    def initialize(self, version, build_data):
        compiler = shutil.which("blood")
        required = ".".join(map(str, MINIMUM_BLOOD))
        if not compiler:
            raise RuntimeError(
                f"Blood not found on PATH. Install Blood {required} or newer."
            )
        source = Path(self.root) / "blood"
        banner = subprocess.check_output(
            [compiler, "--version"], cwd=source, text=True
        ).strip()
        match = re.match(r"blood (\d+)\.(\d+)\.(\d+)(?:\s|$)", banner)
        if not match or tuple(map(int, match.groups())) < MINIMUM_BLOOD:
            raise RuntimeError(
                f"Bloodflow requires Blood {required} or newer; {compiler} reported {banner!r}."
            )
        tag = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        if sys.platform == "darwin" and platform.machine() == "arm64":
            tag = f"macosx_{platform.mac_ver()[0].split('.')[0]}_0_arm64"
            name = "libbloodflow.dylib"
        elif tag == "win_amd64":
            name = "libbloodflow.dll"
        elif tag in ("linux_x86_64", "linux_aarch64"):
            name = "libbloodflow.so"
        else:
            raise RuntimeError(f"No Bloodflow build for {tag}")
        build_data.update(tag=f"py3-none-{tag}", pure_python=False)
        # Never ship a local CPU-tuned library or reuse an editable build.
        self.stage = TemporaryDirectory()
        artifact = Path(self.stage.name) / name
        subprocess.run(
            [compiler, "build", "bloodflow", "--emit", "cdylib", "-o", artifact],
            cwd=source,
            env={**os.environ, "BLOOD_CPU": "generic"},
            check=True,
        )
        if version == "editable":
            shutil.move(artifact, Path(self.root) / "src" / "manim_bloodflow" / name)
        else:
            build_data["force_include"][str(artifact)] = f"manim_bloodflow/{name}"

    def finalize(self, version, build_data, artifact_path):
        self.stage.cleanup()
