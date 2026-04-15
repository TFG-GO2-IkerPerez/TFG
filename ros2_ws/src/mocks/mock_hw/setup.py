from setuptools import find_packages, setup

setup(
    name="mock_hw",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/mock_hw"]),
        ("share/mock_hw", ["package.xml"]),
    ],
    install_requires=["pydantic>=2.7,<3.0", "intent_parser"],
    entry_points={
        "console_scripts": [
            "mock_hri_input = mock_hw.ros_nodes:mock_hri_input_main",
            "mock_go2_bridge = mock_hw.ros_nodes:mock_go2_bridge_main",
            "mock_d1_bridge = mock_hw.ros_nodes:mock_d1_bridge_main",
            "mock_robot_state = mock_hw.ros_nodes:mock_robot_state_main",
            "mock_execution_feedback = mock_hw.ros_nodes:mock_execution_feedback_main",
        ]
    },
    zip_safe=True,
)
