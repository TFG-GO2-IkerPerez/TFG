from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INTERFACES_ROOT = REPO_ROOT / "ros2_ws/src/interfaces/go2_d1_interfaces"
SERVICE_PATH = INTERFACES_ROOT / "srv/SubmitHighLevelCommand.srv"
RESULT_PATH = INTERFACES_ROOT / "msg/ExecutionResult.msg"
PACKAGE_PATH = INTERFACES_ROOT / "package.xml"
SOURCE_ROS_ENV_PATH = REPO_ROOT / "scripts/source_ros_env.sh"
ROS_CLIENT_PATH = (
    REPO_ROOT / "ros2_ws/src/apps/voice_gateway/voice_gateway/ros_client.py"
)
ORCHESTRATOR_PATH = (
    REPO_ROOT / "ros2_ws/src/core/task_manager/task_manager/ros_orchestrator.py"
)


def test_submit_service_carries_explicit_confirmation_counter() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")
    request, response = source.split("---", maxsplit=1)
    assert "bool auto_confirm" in request
    assert "int32 confirmation_count" in request
    assert "bool requires_confirmation" in response
    assert "int32 required_confirmations" in response
    assert "int32 confirmations_provided" in response


def test_execution_result_exposes_confirmation_evidence() -> None:
    source = RESULT_PATH.read_text(encoding="utf-8")
    assert "bool requires_confirmation" in source
    assert "int32 required_confirmations" in source
    assert "int32 confirmations_provided" in source


def test_interface_package_exports_ament_build_type() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")
    assert "<export>" in source
    assert "<build_type>ament_cmake</build_type>" in source


def test_ros_environment_loads_workspace_overlay_without_nounset_leaks() -> None:
    source = SOURCE_ROS_ENV_PATH.read_text(encoding="utf-8")
    assert 'workspace_setup="$_tfg_repo_root/ros2_ws/install/setup.bash"' in source
    assert (
        'if [[ "${TFG_SOURCE_WORKSPACE_OVERLAY:-1}" == "1" '
        '&& -f "$workspace_setup" ]]; then'
    ) in source
    assert "set +u" in source
    assert '. "$workspace_setup"' in source
    assert "set -u" in source


def test_ros_client_and_orchestrator_forward_confirmation_counter() -> None:
    client_source = ROS_CLIENT_PATH.read_text(encoding="utf-8")
    orchestrator_source = ORCHESTRATOR_PATH.read_text(encoding="utf-8")
    assert "request.confirmation_count =" in client_source
    assert "response.required_confirmations" in client_source
    assert "response.confirmations_provided" in client_source
    assert "confirmation_count=(" in orchestrator_source
    assert "response.required_confirmations = outcome.required_confirmations" in (
        orchestrator_source
    )
    assert "response.confirmations_provided = outcome.confirmations_provided" in (
        orchestrator_source
    )
