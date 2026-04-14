cmake_minimum_required(VERSION 3.8)
project(go2_d1_interfaces)

find_package(ament_cmake REQUIRED)
find_package(builtin_interfaces REQUIRED)
find_package(rosidl_default_generators REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/HighLevelCommand.msg"
  "msg/ExecutionResult.msg"
  "srv/SubmitHighLevelCommand.srv"
  DEPENDENCIES builtin_interfaces
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()

