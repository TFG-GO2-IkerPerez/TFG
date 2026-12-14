from glob import glob

from setuptools import find_packages, setup

setup(
    name="perception_bridge",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/perception_bridge"]),
        ("share/perception_bridge", ["package.xml"]),
        ("share/perception_bridge/config", glob("config/*.yaml")),
        ("share/perception_bridge/launch", glob("launch/*.launch.py")),
    ],
    install_requires=[],
    entry_points={
        "console_scripts": [
            "orbital_aruco_base_pose_node = perception_bridge.orbital_aruco_base_pose_node:main",
            "yolo26_perception_node = perception_bridge.yolo26_perception_node:main",
        ],
    },
    zip_safe=True,
)
