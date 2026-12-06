from __future__ import annotations

from pathlib import Path

from vesper_os.core.permissions import PermissionCenter, PermissionRequest
from vesper_os.core.skill_registry import SkillManifest, SkillRegistry
from vesper_os.devheal.doctor import DevEnvironmentDoctor
from vesper_os.project.project_mode import ProjectMode


def test_permission_center_defaults_to_dry_run_for_risky_action(tmp_path: Path):
    center = PermissionCenter(tmp_path / "permissions.json")
    decision = center.check(
        PermissionRequest(
            action_name="delete_file",
            skill_name="SystemSkill",
            risk_level="high",
            reason="test",
            target="demo.txt",
        )
    )
    assert decision.allowed is False
    assert decision.dry_run is True


def test_skill_registry_matches_enabled_skill():
    registry = SkillRegistry()
    registry.register(
        SkillManifest(
            name="ProjectSkill",
            description="Project mode",
            command_patterns=[r"\bscan this project\b"],
        )
    )
    match = registry.match("please scan this project")
    assert match is not None
    assert match.skill.name == "ProjectSkill"


def test_project_mode_redacts_env_values_and_detects_stack(tmp_path: Path):
    (tmp_path / "package.json").write_text('{"scripts":{"dev":"vite"},"dependencies":{"vite":"latest","react":"latest"}}', encoding="utf-8")
    (tmp_path / "main.py").write_text("# TODO: wire app\nprint('ok')\n", encoding="utf-8")
    (tmp_path / ".env").write_text("GEMINI_API_KEY=secret-value\n", encoding="utf-8")

    mode = ProjectMode()
    scan = mode.scan_project(tmp_path)

    assert "Python" in scan.project_type
    assert "React" in scan.project_type
    assert scan.env_files[0]["keys"] == ["GEMINI_API_KEY"]
    assert "secret-value" not in mode.format_report(scan)
    assert scan.todos


def test_dev_doctor_reports_key_presence_without_value(tmp_path: Path):
    (tmp_path / ".env").write_text("GEMINI_API_KEY=secret-value\n", encoding="utf-8")
    report = DevEnvironmentDoctor().diagnose(tmp_path)
    rendered = report.format()
    assert "Gemini key: ok" in rendered
    assert "secret-value" not in rendered
