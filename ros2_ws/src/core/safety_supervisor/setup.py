from setuptools import find_packages, setup

setup(
    name="safety_supervisor",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/safety_supervisor"]),
        ("share/safety_supervisor", ["package.xml"]),
    ],
    install_requires=["pydantic>=2.7,<3.0", "intent_parser"],
    zip_safe=True,
)
