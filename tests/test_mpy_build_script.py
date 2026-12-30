"""Verify MCU and CircuitPython selection in host build/deployment tooling.

Temporary repositories and fake compilers exercise artifact isolation, metadata
rejection, library staging and automatic rebuilds without accessing a device.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

LIB_ENTRIES = (
    "adafruit_minimqtt/__init__.mpy",
    "adafruit_scd30.mpy",
    "adafruit_connection_manager.mpy",
    "adafruit_ahtx0.mpy",
    "adafruit_bme280/__init__.mpy",
    "adafruit_ticks.mpy",
    "adafruit_scd4x.mpy",
    "adafruit_ntp.mpy",
    "adafruit_httpserver/__init__.mpy",
    "adafruit_register/__init__.mpy",
    "adafruit_veml7700.mpy",
    "asyncio/__init__.mpy",
    "adafruit_bme680.mpy",
)


@pytest.fixture
def build_repo(tmp_path):
    """Create a small repository with isolated compiler and library fixtures."""
    repo = tmp_path / "project"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    source = Path(__file__).resolve().parents[1]
    for name in ("nodus_mpy.sh", "deploy_nodus.sh"):
        shutil.copy2(source / "scripts" / name, scripts / name)
    package = repo / "cpynodus_ii"
    package.mkdir()
    (package / "__init__.py").write_text('__version__ = "v0.26.303.1"\n')
    (package / "sample.py").write_text('"""Example build input."""\n')
    (repo / "code.py").write_text('"""Example entrypoint."""\n')
    roots = (
        "circuitPython_9.2.8/libs/adafruit-circuitpython-bundle-9.x-mpy-20250314",
        "circuitPython_10.x.x/adafruit-circuitpython-bundle-10.x-mpy-20260606",
        "circuitPython_10.x.x/adafruit-circuitpython-bundle-10.x-mpy-20261030",
        "circuitPython_11.x.x/adafruit-circuitpython-bundle-11.x-mpy-20261225",
    )
    for root in roots:
        for entry in LIB_ENTRIES:
            library = tmp_path / "mcu_libs" / root / "lib" / entry
            library.parent.mkdir(parents=True, exist_ok=True)
            library.write_bytes(b"C\x06\x00\x1f" + root.encode())
    return repo


def make_compiler(repo, version, abi="6.3"):
    """Write a fake compiler with a selectable version and ABI banner."""
    compiler = repo / ("compiler-" + version)
    banner = "CircuitPython {} on 2026-09-14; mpy-cross emitting mpy v{}".format(
        version, abi
    )
    compiler.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        "if '--version' in sys.argv:\n"
        f"    print({banner!r})\n"
        "else:\n"
        "    output = Path(sys.argv[sys.argv.index('-o') + 1])\n"
        "    output.write_bytes(b'C\\x06\\x00\\x1f__version__\\nv0.26.303.1\\n')\n"
    )
    compiler.chmod(0o755)
    return compiler


def run_script(repo, name, *args, compiler=None):
    """Run one script without inheriting machine-specific compiler overrides."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MPY_CROSS")
    }
    if compiler:
        env["MPY_CROSS"] = str(compiler)
    return subprocess.run(
        [str(repo / "scripts" / name), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "target,default", [("pico2w", "9.2.8"), ("xesp32s3", "10.2.1")]
)
@pytest.mark.parametrize("explicit", [False, True])
def test_build_selects_version_compiler_and_libraries(
    build_repo, target, default, explicit
):
    version = "10.3.1" if explicit else default
    compiler = make_compiler(build_repo, version)
    args = ["--target", target, "--compiler", str(compiler)]
    root = build_repo / "build" / "firmware" / target
    if explicit:
        args += ["--circuitpython-version", version]
        root /= version
    result = run_script(build_repo, "nodus_mpy.sh", *args)
    assert result.returncode == 0, result.stderr
    info = dict(
        line.split("=", 1) for line in (root / "BUILD_INFO").read_text().splitlines()
    )
    assert info["circuitpython"] == version
    assert info["target"] == target
    assert info["compiler"] == str(compiler)
    assert info["stage_libs"] == "1"
    assert set(p.name for p in (root / "cpynodus_ii").iterdir()) == {
        "__init__.mpy",
        "sample.mpy",
    }
    if explicit:
        assert "20261030/lib" in info["lib_source"]
    for entry in LIB_ENTRIES:
        assert (root / "lib" / entry).read_bytes() == (
            Path(info["lib_source"]) / entry
        ).read_bytes()


def test_clean_1031_build_preserves_default_artifacts(build_repo):
    default = build_repo / "build/firmware/pico2w"
    default.mkdir(parents=True)
    (default / "BUILD_INFO").write_text("baseline\n")
    selected = default / "10.3.1"
    selected.mkdir()
    (selected / "stale.mpy").write_bytes(b"stale")
    compiler = make_compiler(build_repo, "10.3.1")
    result = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--target",
        "pico2w",
        "--circuitpython-version",
        "10.3.1",
        "--clean",
        compiler=compiler,
    )
    assert result.returncode == 0, result.stderr
    assert (default / "BUILD_INFO").read_text() == "baseline\n"
    assert not (selected / "stale.mpy").exists()


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
@pytest.mark.parametrize("explicit_compiler", [False, True])
def test_existing_dirty_928_compiler_builds_and_deploys(build_repo, explicit_compiler):
    compiler = make_compiler(build_repo, "9.2.8-dirty")
    discovered = build_repo.parent / "mcu_libs/mpy-cross/mpy-cross"
    discovered.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(compiler, discovered)
    args = ["--target", "pico2w", "--circuitpython-version", "9.2.8"]
    if explicit_compiler:
        args += ["--compiler", str(compiler)]
    built = run_script(build_repo, "nodus_mpy.sh", *args)
    assert built.returncode == 0, built.stderr
    info = build_repo / "build/firmware/pico2w/BUILD_INFO"
    assert "circuitpython=9.2.8\n" in info.read_text()
    assert "CircuitPython 9.2.8-dirty on " in info.read_text()
    deployed = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(build_repo / "destination"),
        "--mode",
        "staging",
        "--content",
        "pico2w-mpy",
        "--circuitpython-version",
        "9.2.8",
    )
    assert deployed.returncode == 0, deployed.stderr
    assert "Running scripts/nodus_mpy.sh" not in deployed.stdout
    assert (build_repo / "destination/cpynodus_ii/sample.mpy").exists()


@pytest.mark.parametrize(
    "version,abi", [("10.2.1", "6.3"), ("10.3.10", "6.3"), ("10.3.1", "5")]
)
def test_build_rejects_wrong_compiler_before_writing(build_repo, version, abi):
    compiler = make_compiler(build_repo, version, abi)
    result = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--target",
        "pico2w",
        "--circuitpython-version",
        "10.3.1",
        "--compiler",
        str(compiler),
    )
    assert result.returncode != 0
    assert "MPY compiler must" in result.stderr
    assert not (build_repo / "build").exists()


@pytest.mark.parametrize(
    "target,version",
    [("pico2w", "10.2.1"), ("xesp32s3", "9.2.8"), ("pico2w", "11.0.0")],
)
def test_build_rejects_unsupported_runtime(build_repo, target, version):
    result = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--target",
        target,
        "--circuitpython-version",
        version,
    )
    assert result.returncode == 2
    assert "Unsupported CircuitPython" in result.stderr


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
@pytest.mark.parametrize(
    "target,version,bundle_date",
    [
        ("pico2w", "10.3.1", "20261030"),
        ("xesp32s3", "10.3.1", "20261030"),
        ("pico2w", "11.0.1", "20261225"),
    ],
)
def test_deploy_builds_and_stages_selected_version(
    build_repo, target, version, bundle_date
):
    compiler = make_compiler(build_repo, version)
    if version == "11.0.1":
        discovered = (
            build_repo.parent
            / "mcu_libs/circuitpython-11.0.1/mpy-cross/build/mpy-cross"
        )
        discovered.parent.mkdir(parents=True)
        compiler.rename(discovered)
        compiler = None
    destination = build_repo / "destination"
    destination.mkdir()
    (destination / "settings.toml").write_text("preserve settings\n")
    package = destination / "cpynodus_ii"
    package.mkdir()
    (package / "sample.py").write_text("old source")
    result = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(destination),
        "--mode",
        "staging",
        "--content",
        target + "-mpy",
        "--circuitpython-version",
        version,
        compiler=compiler,
    )
    assert result.returncode == 0, result.stderr
    assert f"--circuitpython-version {version}" in result.stdout
    assert (package / "sample.mpy").exists()
    assert not (package / "sample.py").exists()
    assert (destination / "settings.toml").read_text() == "preserve settings\n"
    info = build_repo / "build/firmware" / target / version / "BUILD_INFO"
    assert f"circuitpython={version}\n" in info.read_text()
    assert bundle_date in (destination / "lib/adafruit_ntp.mpy").read_bytes().decode()


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
def test_cp11_deploy_removes_obsolete_register_initializer(build_repo):
    built = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--circuitpython-version",
        "11.0.1",
        compiler=make_compiler(build_repo, "11.0.1"),
    )
    assert built.returncode == 0, built.stderr
    staged = build_repo / "build/firmware/pico2w/11.0.1/lib"
    (staged / "adafruit_register/optional.py").write_bytes(b"bundled source")
    (staged / "adafruit_register/optional.mpy").write_bytes(b"bundled bytecode")
    excluded = staged / "adafruit_register/tests"
    excluded.mkdir()
    (excluded / "fixture.mpy").touch()

    destination = build_repo / "CIRCUITPY-test"
    register = destination / "lib/adafruit_register"
    (register / "tests").mkdir(parents=True)
    old_initializer = register / "__init__.py"
    old_initializer.touch()
    (register / "extra.py").write_bytes(b"device library")
    (register / "tests/fixture.py").write_bytes(b"excluded source")
    args = (
        "--target", str(destination), "--content", "pico2w-mpy",
        "--circuitpython-version", "11.0.1", "--keep-reboot-log",
    )
    preview = run_script(build_repo, "deploy_nodus.sh", *args, "--dry-run")
    assert preview.returncode == 0, preview.stderr
    path = "lib/adafruit_register/__init__.py"
    assert f"Would remove {path}" in preview.stdout
    assert old_initializer.is_file()

    obstruction = register / "__init__.mpy"
    obstruction.mkdir()
    (obstruction / "contents").touch()
    failed = run_script(build_repo, "deploy_nodus.sh", *args)
    assert failed.returncode != 0
    assert old_initializer.is_file()

    (obstruction / "contents").unlink()
    obstruction.rmdir()
    deployed = run_script(build_repo, "deploy_nodus.sh", *args)
    assert deployed.returncode == 0, deployed.stderr
    assert f"Removed {path}" in deployed.stdout
    assert not old_initializer.exists()
    assert obstruction.read_bytes() == (
        staged / "adafruit_register/__init__.mpy"
    ).read_bytes()
    assert (register / "extra.py").read_bytes() == b"device library"
    assert (register / "optional.py").read_bytes() == b"bundled source"
    assert (register / "tests/fixture.py").read_bytes() == b"excluded source"


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
def test_deploy_dry_run_does_not_build_or_copy(build_repo):
    destination = build_repo / "destination"
    destination.mkdir()
    result = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(destination),
        "--mode",
        "staging",
        "--content",
        "pico2w-mpy",
        "--circuitpython-version",
        "10.3.1",
        "--dry-run",
    )
    assert result.returncode == 0, result.stderr
    assert "--circuitpython-version 10.3.1" in result.stdout
    assert not (build_repo / "build").exists()
    assert list(destination.iterdir()) == []


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
@pytest.mark.parametrize(
    "key,value",
    [
        ("target", "xesp32s3"),
        ("circuitpython", "9.2.8"),
        ("compiler_version", "CircuitPython 10.3.10 on test; mpy v6.3"),
        ("mpy_abi", "mpy v5"),
        ("stage_libs", "0"),
    ],
)
def test_deploy_rejects_mismatched_metadata_before_copy(build_repo, key, value):
    compiler = make_compiler(build_repo, "10.3.1")
    built = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--target",
        "pico2w",
        "--circuitpython-version",
        "10.3.1",
        compiler=compiler,
    )
    assert built.returncode == 0, built.stderr
    info = build_repo / "build/firmware/pico2w/10.3.1/BUILD_INFO"
    lines = info.read_text().splitlines()
    info.write_text(
        "\n".join(
            key + "=" + value if line.startswith(key + "=") else line for line in lines
        )
        + "\n"
    )
    # A mismatched build must trigger a rebuild, and a wrong compiler must
    # stop that rebuild before staged files can reach the destination.
    wrong = make_compiler(build_repo, "10.2.1")
    destination = build_repo / "destination"
    destination.mkdir()
    result = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(destination),
        "--mode",
        "staging",
        "--content",
        "pico2w-mpy",
        "--circuitpython-version",
        "10.3.1",
        compiler=wrong,
    )
    assert result.returncode != 0
    assert "--circuitpython-version 10.3.1" in result.stdout
    assert "Could not find a CircuitPython 10.3.1 MPY compiler" in result.stderr
    assert list(destination.iterdir()) == []


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
def test_default_deploy_ignores_sibling_1031_build(build_repo):
    for version_args, version in (
        ([], "9.2.8"),
        (["--circuitpython-version", "10.3.1"], "10.3.1"),
    ):
        built = run_script(
            build_repo,
            "nodus_mpy.sh",
            "--target",
            "pico2w",
            *version_args,
            compiler=make_compiler(build_repo, version),
        )
        assert built.returncode == 0, built.stderr
    destination = build_repo / "destination"
    result = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(destination),
        "--mode",
        "staging",
        "--content",
        "pico2w-mpy",
    )
    assert result.returncode == 0, result.stderr
    assert "Running scripts/nodus_mpy.sh" not in result.stdout
    library = (destination / "lib/adafruit_ntp.mpy").read_bytes()
    assert b"bundle-9.x-mpy-20250314" in library


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
def test_mpy_drive_redeploy_skips_identical_modules_and_libraries(build_repo):
    destination = build_repo / "CIRCUITPY-test"
    args = (
        "--target", str(destination), "--content", "pico2w-mpy", "--keep-reboot-log",
    )
    deployed = run_script(
        build_repo, "deploy_nodus.sh", *args,
        compiler=make_compiler(build_repo, "9.2.8"),
    )
    assert deployed.returncode == 0, deployed.stderr

    deployed_paths = (
        destination / "cpynodus_ii/sample.mpy",
        destination / "lib/adafruit_ntp.mpy",
    )
    for path in deployed_paths:
        os.utime(path, (1_600_000_000, 1_600_000_000))
    before = [path.stat() for path in deployed_paths]

    deployed = run_script(build_repo, "deploy_nodus.sh", *args)
    assert deployed.returncode == 0, deployed.stderr
    for path, previous in zip(deployed_paths, before):
        current = path.stat()
        assert current.st_mtime_ns == previous.st_mtime_ns
        assert current.st_ctime_ns == previous.st_ctime_ns


def test_clean_default_preserves_1031_artifacts(build_repo):
    selected = build_repo / "build/firmware/pico2w/10.3.1"
    selected.mkdir(parents=True)
    (selected / "BUILD_INFO").write_text("10.3.1 baseline\n")
    result = run_script(
        build_repo,
        "nodus_mpy.sh",
        "--target",
        "pico2w",
        "--clean",
        compiler=make_compiler(build_repo, "9.2.8"),
    )
    assert result.returncode == 0, result.stderr
    assert (selected / "BUILD_INFO").read_text() == "10.3.1 baseline\n"


@pytest.mark.parametrize(
    "content,version",
    [("runtime", "10.3.1"), ("pico2w-mpy", "10.2.1"), ("xesp32s3-mpy", "9.2.8")],
)
def test_deploy_rejects_invalid_version_selection(build_repo, content, version):
    result = run_script(
        build_repo,
        "deploy_nodus.sh",
        "--target",
        str(build_repo / "destination"),
        "--mode",
        "staging",
        "--content",
        content,
        "--circuitpython-version",
        version,
    )
    assert result.returncode == 2
    assert not (build_repo / "destination").exists()


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync unavailable")
@pytest.mark.parametrize("content", ["full", "runtime", "pico2w-mpy", "xesp32s3-mpy"])
def test_format_cleanup_waits_for_successful_package_copy(build_repo, content):
    compiled = content.endswith("-mpy")
    extension, shadow = ("mpy", "py") if compiled else ("py", "mpy")
    if compiled:
        target = content.removesuffix("-mpy")
        version = "9.2.8" if target == "pico2w" else "10.2.1"
        built = run_script(
            build_repo,
            "nodus_mpy.sh",
            "--target",
            target,
            compiler=make_compiler(build_repo, version),
        )
        assert built.returncode == 0, built.stderr
        # An orphan left in a build tree is outside the release's source list.
        orphan = build_repo / "build/firmware" / target / "cpynodus_ii/retired.mpy"
        orphan.write_bytes(b"stale build")
    destination = build_repo.parent / "target"
    package = destination / "cpynodus_ii"
    package.mkdir(parents=True)
    for stem in ("__init__", "sample", "operator"):
        (package / f"{stem}.{shadow}").write_bytes(b"previous")
    # A nonempty directory in place of a module makes a real rsync transfer fail.
    obstruction = package / f"sample.{extension}"
    obstruction.mkdir()
    (obstruction / "contents").touch()
    args = ("--content", content, "--target", str(destination), "--keep-reboot-log")
    failed = run_script(build_repo, "deploy_nodus.sh", *args)
    assert failed.returncode != 0
    for stem in ("__init__", "sample"):
        assert (package / f"{stem}.{shadow}").read_bytes() == b"previous"
    (obstruction / "contents").unlink()
    obstruction.rmdir()
    retried = run_script(build_repo, "deploy_nodus.sh", *args)
    assert retried.returncode == 0, retried.stderr
    for stem in ("__init__", "sample"):
        assert (package / f"{stem}.{extension}").is_file()
        assert not (package / f"{stem}.{shadow}").exists()
    assert (package / f"operator.{shadow}").is_file()
    assert not (package / "retired.mpy").exists()
