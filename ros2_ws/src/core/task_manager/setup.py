from setuptools import find_packages, setup

setup(
    name="task_manager",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/task_manager"]),
        ("share/task_manager", ["package.xml"]),
    ],
    install_requires=[
        "pydantic>=2.7,<3.0",
        "PyYAML>=6.0,<7.0",
        "go2_bridge",
        "intent_parser",
        "safety_supervisor",
        "mock_hw",
    ],
    entry_points={
        "console_scripts": [
            "voice_orchestrator = task_manager.ros_orchestrator:main",
        ]
    },
    zip_safe=True,
)
