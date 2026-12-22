"""prestartup_script.py runs pip only when the pinned package is not there yet.

The script used to start ``pip install comfyui-frontend-package==<pin>`` on
every boot. With the pin already installed that changes nothing and costs about
a second, in the part of the boot that runs before ComfyUI imports anything.

Run with ``python -m unittest discover tests`` from the repository root.
ComfyUI and transformers are not needed: both are stubbed. (pytest stumbles
over the node's own ``__init__.py`` at the root, which only imports inside
ComfyUI; unittest does not look at it.)
"""

import importlib.metadata
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    from packaging.requirements import Requirement
except ImportError:  # pragma: no cover
    Requirement = None

SCRIPT = Path(__file__).resolve().parents[1] / "prestartup_script.py"
PIN = "comfyui-frontend-package==1.30.6"


def run_prestartup(requirements: str, installed: dict):
    """Run the script the way ComfyUI does and return the pip commands it started."""
    comfyui_dir = tempfile.TemporaryDirectory()
    Path(comfyui_dir.name, "requirements.txt").write_text(requirements)

    folder_paths = types.ModuleType("folder_paths")
    folder_paths.base_path = comfyui_dir.name
    transformers = types.ModuleType("transformers")
    transformers.CLIPTokenizer = object

    def version(name):
        if name not in installed:
            raise importlib.metadata.PackageNotFoundError(name)
        value = installed[name]
        if isinstance(value, Exception):
            raise value
        return value

    with mock.patch.dict(sys.modules, {"folder_paths": folder_paths, "transformers": transformers}), mock.patch(
        "subprocess.check_call"
    ) as check_call, mock.patch("importlib.metadata.version", side_effect=version):
        spec = importlib.util.spec_from_file_location("runcomfy_helper_prestartup", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        finally:
            comfyui_dir.cleanup()
    return [call.args[0][1:] for call in check_call.call_args_list]


@unittest.skipIf(Requirement is None, "packaging is not installed")
class PrestartupPipTest(unittest.TestCase):
    def test_pinned_version_already_installed_starts_no_pip(self):
        commands = run_prestartup(f"torch\n{PIN}\n", {"comfyui-frontend-package": "1.30.6"})

        self.assertEqual(commands, [])

    def test_other_version_installed_installs_the_pin(self):
        commands = run_prestartup(f"{PIN}\n", {"comfyui-frontend-package": "1.29.0"})

        self.assertEqual(commands, [["-m", "pip", "install", PIN]])

    def test_package_missing_installs_the_pin(self):
        commands = run_prestartup(f"{PIN}\n", {})

        self.assertEqual(commands, [["-m", "pip", "install", PIN]])

    def test_range_is_judged_like_pip_would(self):
        requirement = "comfyui-frontend-package>=1.30"

        self.assertEqual(run_prestartup(requirement, {"comfyui-frontend-package": "1.31.0"}), [])
        self.assertEqual(
            run_prestartup(requirement, {"comfyui-frontend-package": "1.29.9"}),
            [["-m", "pip", "install", requirement]],
        )

    def test_unreadable_metadata_leaves_the_decision_to_pip(self):
        commands = run_prestartup(f"{PIN}\n", {"comfyui-frontend-package": ValueError("broken METADATA")})

        self.assertEqual(commands, [["-m", "pip", "install", PIN]])

    def test_requirement_this_cannot_judge_goes_to_pip(self):
        for requirement in (
            'comfyui-frontend-package==1.30.6; python_version >= "3.9"',
            "comfyui-frontend-package[extra]==1.30.6",
        ):
            with self.subTest(requirement=requirement):
                commands = run_prestartup(requirement, {"comfyui-frontend-package": "1.30.6"})
                self.assertEqual(len(commands), 1)
                self.assertEqual(commands[0][:3], ["-m", "pip", "install"])

    def test_package_not_in_requirements_is_left_alone(self):
        commands = run_prestartup("torch\nnumpy>=1.25\n", {})

        self.assertEqual(commands, [])

    def test_comment_lines_are_still_ignored(self):
        commands = run_prestartup(f"# pinned by ComfyUI\n\n{PIN}\n", {"comfyui-frontend-package": "1.30.6"})

        self.assertEqual(commands, [])


if __name__ == "__main__":
    unittest.main()
