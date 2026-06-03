from setuptools import find_packages, setup


setup(
    name="control_center",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    package_data={"control_center": ["static/*"]},
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/control_center"]),
        ("share/control_center", ["package.xml"]),
    ],
    install_requires=[
        "fastapi>=0.110,<1.0",
        "uvicorn>=0.29,<1.0",
        "httpx>=0.27,<1.0",
        "pydantic>=2.7,<3.0",
    ],
    zip_safe=True,
)
