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
    ],
    install_requires=[],
    entry_points={"console_scripts": []},
    zip_safe=True,
)
