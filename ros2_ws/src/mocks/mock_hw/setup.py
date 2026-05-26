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
            "active_exploration_node = mock_hw.active_exploration_node:main",
            "circuit_analyzer_node = mock_hw.circuit_analyzer_node:main",
            "turtlebot_hri_adapter = mock_hw.turtlebot_sim_adapter:main",
        ],
    },
    zip_safe=True,
)
