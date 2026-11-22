"""The examples in the writing-an-analyser guide are real: copy them out and run them."""

import re
import subprocess
import sys
from pathlib import Path

GUIDE = Path(__file__).parents[1] / "docs" / "guide" / "writing-an-analyser.md"


def test_the_guides_minimal_analyser_and_its_self_test_run(tmp_path):
    blocks = re.findall(r"```python\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.DOTALL)
    (tmp_path / "mean_deviation.py").write_text(blocks[0], encoding="utf-8")
    test = tmp_path / "mean_deviation_test.py"
    test.write_text(blocks[1], encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "workbench.sdk.selftest", str(test)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    # and the analyser itself returns a passing verdict on a quiet tone
    ran = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            (
                "import sys; sys.path.insert(0, sys.argv[1]); import mean_deviation as m;"
                "from workbench.sdk import synthetic;"
                "k, c = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0));"
                "print(m.analyse(k, c)['verdict']['status'])"
            ),
            str(tmp_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert ran.stdout.strip() == "pass", ran.stdout + ran.stderr
