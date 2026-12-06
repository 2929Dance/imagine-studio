import importlib.util
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("setup_backends", ROOT / "scripts" / "setup_backends.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_web_only_skips_gpu_and_rendering_setup(tmp_path):
    with (
        patch.object(setup, "ENGINES", tmp_path / "engines"),
        patch.object(setup, "probe_gpu", side_effect=AssertionError("GPU should not be probed")),
        patch.object(setup, "need"),
        patch.object(setup, "run") as run,
        patch.object(setup, "install_apps") as apps,
        patch.object(setup, "setup_comfy", side_effect=AssertionError("ComfyUI should be skipped")),
        patch.object(setup, "install_llama", side_effect=AssertionError("llama.cpp should be skipped")),
    ):
        assert setup.main(["--web-only", "--verify"]) == 0
    apps.assert_called_once_with()
    assert run.call_count == 1
    assert str(run.call_args.args[0][-1]).endswith("install_demo.py")


def test_rendering_preflight_fails_before_setup(tmp_path):
    with (
        patch.object(setup, "ENGINES", tmp_path / "engines"),
        patch.object(setup, "probe_gpu", return_value=""),
        patch.object(setup, "run") as run,
    ):
        assert setup.main(["--skip-comfy", "--skip-app"]) == 1
    run.assert_not_called()


def test_generated_files_excludes_caches_without_touching_tracked_files(tmp_path):
    repository = tmp_path / "repo"
    (repository / ".git" / "info").mkdir(parents=True)
    exclude = repository / ".git" / "info" / "exclude"
    exclude.write_text("keep-me/\n", encoding="utf8")
    setup.ensure_excludes(repository)
    setup.ensure_excludes(repository)
    lines = exclude.read_text(encoding="utf8").splitlines()
    assert lines[0] == "keep-me/"
    assert lines.count("__pycache__/") == 1
    assert "*.py[cod]" in lines and ".venv/" in lines


def test_requirement_installs_are_skipped_when_unchanged(tmp_path):
    comfy = tmp_path / "ComfyUI"
    venv = comfy / ".venv"
    requirements = comfy / "requirements.txt"
    venv.mkdir(parents=True)
    requirements.write_text("torch==1\n", encoding="utf8")
    python = venv / "python"
    with (
        patch.object(setup, "COMFY_DIR", comfy),
        patch.object(setup, "run") as run,
    ):
        setup.install_requirements(python, requirements, ".requirements.sha256")
        setup.install_requirements(python, requirements, ".requirements.sha256")
        assert run.call_count == 1
        requirements.write_text("torch==2\n", encoding="utf8")
        setup.install_requirements(python, requirements, ".requirements.sha256")
        assert run.call_count == 2


def test_llama_release_copies_cuda_runtime_libraries_from_separate_archive(tmp_path):
    extracted = tmp_path / "extracted"
    bin_dir = extracted / "bin"
    cuda_dir = extracted / "cuda"
    bin_dir.mkdir(parents=True)
    cuda_dir.mkdir()
    (bin_dir / "llama-server").write_text("server", encoding="utf8")
    for name in ("libcudart.so.13", "libcublas.so.13", "libcublasLt.so.13"):
        (cuda_dir / name).write_text(name, encoding="utf8")

    target = tmp_path / "llama.cpp"
    with patch.object(setup, "LLAMA_DIR", target):
        copied = setup.copy_llama_release(extracted, setup.LLAMA_DIR / "llama-server")

    assert copied.is_file()
    assert all((target / name).is_file() for name in (
        "libcudart.so.13", "libcublas.so.13", "libcublasLt.so.13",
    ))


def test_baked_repository_skips_clone_and_git_update(tmp_path):
    repository = tmp_path / "ComfyUI"
    repository.mkdir()
    (repository / ".imagine-baked").touch()
    with patch.object(setup, "run") as run:
        setup.ensure_repo("https://example.invalid/repo.git", repository, None, update=True)
    run.assert_not_called()
