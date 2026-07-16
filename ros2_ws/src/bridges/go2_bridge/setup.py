from setuptools import find_packages, setup

setup(
    name="go2_bridge",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/go2_bridge"]),
        ("share/go2_bridge", ["package.xml"]),
        ("share/go2_bridge/config", ["config/go2_bridge.yaml"]),
        (
            "share/go2_bridge/launch",
            [
                "launch/go2_action_state_adapter.launch.py",
                "launch/go2_telemetry_adapter.launch.py",
            ],
        ),
    ],
    install_requires=[],
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "go2_action_state_adapter = go2_bridge.action_state_adapter_node:main",
            "go2_command_bridge = go2_bridge.command_bridge_node:main",
            "go2_telemetry_adapter = go2_bridge.telemetry_adapter_node:main",
        ]
    },
    zip_safe=True,
)
