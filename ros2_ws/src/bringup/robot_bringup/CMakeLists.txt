cmake_minimum_required(VERSION 3.8)
project(bringup)

find_package(ament_cmake REQUIRED)

# Gazebo runs natively on the Ubuntu host.  The voice/control images also build
# this package to install launch assets, but intentionally do not carry the
# graphical Gazebo development stack.  Keep the visual-only plugin host-local
# instead of coupling the gateway container to simulation dependencies.
find_package(gazebo_dev QUIET)
find_package(gazebo_ros QUIET)
find_package(geometry_msgs QUIET)
find_package(rclcpp QUIET)
find_package(sensor_msgs QUIET)

if(gazebo_dev_FOUND AND gazebo_ros_FOUND AND geometry_msgs_FOUND AND rclcpp_FOUND AND sensor_msgs_FOUND)
  add_library(tfg_d1_visual_pose_controller SHARED src/d1_visual_pose_controller.cpp)
  add_library(tfg_sim_planar_rest_damper SHARED src/sim_planar_rest_damper.cpp)
  target_compile_features(tfg_d1_visual_pose_controller PUBLIC cxx_std_17)
  target_compile_features(tfg_sim_planar_rest_damper PUBLIC cxx_std_17)
  target_include_directories(tfg_d1_visual_pose_controller PRIVATE ${GAZEBO_INCLUDE_DIRS})
  target_include_directories(tfg_sim_planar_rest_damper PRIVATE ${GAZEBO_INCLUDE_DIRS})
  target_link_libraries(tfg_d1_visual_pose_controller ${GAZEBO_LIBRARIES})
  target_link_libraries(tfg_sim_planar_rest_damper ${GAZEBO_LIBRARIES})
  ament_target_dependencies(
    tfg_d1_visual_pose_controller
    gazebo_dev
    gazebo_ros
    rclcpp
    sensor_msgs
  )
  ament_target_dependencies(
    tfg_sim_planar_rest_damper
    gazebo_dev
    gazebo_ros
    geometry_msgs
    rclcpp
  )
  install(
    TARGETS tfg_d1_visual_pose_controller tfg_sim_planar_rest_damper
    LIBRARY DESTINATION lib
  )
else()
  message(STATUS "Gazebo development stack unavailable; skipping host-only D1 visual plugin")
endif()

install(DIRECTORY launch models urdf DESTINATION share/${PROJECT_NAME})

ament_package()
