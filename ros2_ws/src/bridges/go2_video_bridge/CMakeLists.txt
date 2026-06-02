cmake_minimum_required(VERSION 3.8)
project(go2_video_bridge)

find_package(ament_cmake REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(OpenCV REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(tf2_ros REQUIRED)
find_package(unitree_go REQUIRED)

add_executable(go2_front_video_relay src/go2_front_video_relay.cpp)
target_compile_features(go2_front_video_relay PUBLIC cxx_std_17)
target_include_directories(go2_front_video_relay PRIVATE ${OpenCV_INCLUDE_DIRS})
target_link_libraries(go2_front_video_relay ${OpenCV_LIBRARIES})
ament_target_dependencies(
  go2_front_video_relay
  geometry_msgs
  rclcpp
  sensor_msgs
  tf2_ros
  unitree_go
)

install(TARGETS go2_front_video_relay DESTINATION lib/${PROJECT_NAME})

ament_package()
