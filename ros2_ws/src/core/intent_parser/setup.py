from setuptools import find_packages, setup

setup(
    name="intent_parser",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/intent_parser"]),
        ("share/intent_parser", ["package.xml"]),
    ],
    install_requires=["pydantic>=2.7,<3.0"],
    zip_safe=True,
)
