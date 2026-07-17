from setuptools import find_packages, setup

setup(
    name="voice_gateway",
    version="0.1.0",
    packages=find_packages(),
    include_package_data=True,
    package_data={"voice_gateway": ["static/*"]},
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/voice_gateway"]),
        ("share/voice_gateway", ["package.xml"]),
    ],
    install_requires=[
        "fastapi>=0.110,<1.0",
        "uvicorn>=0.29,<1.0",
        "python-multipart>=0.0.9,<1.0",
        "pydantic>=2.7,<3.0",
        "jsonschema>=4.18,<5.0",
        "httpx>=0.27,<1.0",
        "go2_bridge",
        "intent_parser",
        "safety_supervisor",
        "task_manager",
        "perception_bridge",
    ],
    zip_safe=True,
)
