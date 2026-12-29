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

SUPPORTED_BLOOD = ("0.0.25", "0.0.26")


class BloodBuild(BuildHookInterface):
    def initialize(self, version, build_data):
        compiler = shutil.which("blood")
        required = " or ".join(SUPPORTED_BLOOD)
        if not compiler:
            raise RuntimeError(f"Blood not found on PATH. Install Blood {required}.")
        source = Path(self.root) / "blood"
        banner = subprocess.check_output(
            [compiler, "--version"], cwd=source, text=True
        ).strip()
        fields = banner.split()
        if len(fields) < 2 or fields[0] != "blood" or fields[1] not in SUPPORTED_BLOOD:
            raise RuntimeError(
                f"Bloodflow requires Blood {required}; {compiler} reported {banner!r}."
            )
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
                cwd=source,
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
