// Simulation-only forward-kinematics controller for the visual D1 stand-in.

#include <gazebo/common/Events.hh>
#include <gazebo/common/Plugin.hh>
#include <gazebo/physics/physics.hh>
#include <gazebo_ros/node.hpp>
#include <ignition/math/Pose3.hh>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/joint_state.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace tfg_sim
{

class D1VisualPoseController : public gazebo::ModelPlugin
{
public:
  void Load(gazebo::physics::ModelPtr model, sdf::ElementPtr sdf) override
  {
    model_ = std::move(model);
    node_ = gazebo_ros::Node::Get(sdf);

    if (!sdf->HasElement("target_model") || !sdf->HasElement("trunk_link")) {
      RCLCPP_ERROR(
        node_->get_logger(),
        "D1 visual controller requires <target_model> and <trunk_link>");
      return;
    }
    const auto target_model_name = sdf->Get<std::string>("target_model");
    target_model_ = model_->GetWorld()->ModelByName(target_model_name);
    if (!target_model_) {
      RCLCPP_ERROR(
        node_->get_logger(), "D1 visual target model '%s' is missing",
        target_model_name.c_str());
      return;
    }
    const auto trunk_name = sdf->Get<std::string>("trunk_link");
    trunk_link_ = target_model_->GetLink(trunk_name);
    if (!trunk_link_) {
      RCLCPP_ERROR(
        node_->get_logger(), "D1 visual target link '%s::%s' is missing",
        target_model_name.c_str(), trunk_name.c_str());
      return;
    }

    if (!LoadArmLink(sdf, "mount_link", arm_links_[0]) ||
      !LoadArmLink(sdf, "pan_link", arm_links_[1]) ||
      !LoadArmLink(sdf, "upper_arm_link", arm_links_[2]) ||
      !LoadArmLink(sdf, "forearm_link", arm_links_[3]) ||
      !LoadArmLink(sdf, "wrist_link", arm_links_[4]) ||
      !LoadArmLink(sdf, "left_finger_link", arm_links_[5]) ||
      !LoadArmLink(sdf, "right_finger_link", arm_links_[6]))
    {
      return;
    }

    if (!sdf->HasElement("joint_name")) {
      RCLCPP_ERROR(node_->get_logger(), "D1 visual controller has no joint_name entries");
      return;
    }
    auto joint_element = sdf->GetElement("joint_name");
    while (joint_element) {
      joint_names_.push_back(joint_element->Get<std::string>());
      joint_element = joint_element->GetNextElement("joint_name");
    }
    if (joint_names_.size() != joint_limits_.size()) {
      RCLCPP_ERROR(
        node_->get_logger(), "D1 visual controller requires exactly %zu semantic joints",
        joint_limits_.size());
      joint_names_.clear();
      return;
    }

    std::istringstream initial_stream(
      sdf->Get<std::string>("initial_positions", "0 0 0 0 0.04 0.04").first);
    double value = 0.0;
    while (initial_stream >> value) {
      applied_positions_.push_back(value);
    }
    if (applied_positions_.size() != joint_names_.size()) {
      RCLCPP_ERROR(
        node_->get_logger(), "D1 visual initial_positions has %zu values for %zu joints",
        applied_positions_.size(), joint_names_.size());
      applied_positions_.clear();
      return;
    }
    for (std::size_t index = 0; index < applied_positions_.size(); ++index) {
      applied_positions_[index] = std::clamp(
        applied_positions_[index], joint_limits_[index].first, joint_limits_[index].second);
    }
    target_positions_ = applied_positions_;

    const double update_rate = sdf->Get<double>("update_rate", 60.0).first;
    update_period_s_ = update_rate > 0.0 ? 1.0 / update_rate : 0.0;
    revolute_speed_ = std::max(0.0, sdf->Get<double>("revolute_speed", 1.4).first);
    prismatic_speed_ = std::max(0.0, sdf->Get<double>("prismatic_speed", 0.08).first);
    last_update_time_ = model_->GetWorld()->SimTime();

    ApplyVisualForwardKinematics(trunk_link_->WorldPose());
    const auto qos = rclcpp::QoS(rclcpp::KeepLast(1)).reliable();
    subscription_ = node_->create_subscription<sensor_msgs::msg::JointState>(
      "joint_command", qos,
      std::bind(&D1VisualPoseController::OnCommand, this, std::placeholders::_1));
    update_connection_ = gazebo::event::Events::ConnectWorldUpdateBegin(
      std::bind(&D1VisualPoseController::OnUpdate, this, std::placeholders::_1));

    RCLCPP_INFO(
      node_->get_logger(),
      "D1 visual FK controller ready: %zu semantic joints, following %s::%s with "
      "model-level physical isolation",
      joint_names_.size(), target_model_name.c_str(), trunk_name.c_str());
  }

private:
  bool LoadArmLink(
    const sdf::ElementPtr & sdf, const std::string & tag,
    gazebo::physics::LinkPtr & destination)
  {
    if (!sdf->HasElement(tag)) {
      RCLCPP_ERROR(node_->get_logger(), "D1 visual controller has no <%s>", tag.c_str());
      return false;
    }
    const auto name = sdf->Get<std::string>(tag);
    destination = model_->GetLink(name);
    if (!destination) {
      RCLCPP_ERROR(
        node_->get_logger(), "D1 visual arm link '%s::%s' is missing",
        model_->GetName().c_str(), name.c_str());
      return false;
    }
    return true;
  }

  void OnCommand(const sensor_msgs::msg::JointState::SharedPtr message)
  {
    if (message->name.size() != message->position.size()) {
      return;
    }
    std::vector<double> candidate(joint_names_.size(), 0.0);
    std::vector<bool> seen(joint_names_.size(), false);
    for (std::size_t input = 0; input < message->name.size(); ++input) {
      const auto found = std::find(joint_names_.begin(), joint_names_.end(), message->name[input]);
      if (found == joint_names_.end() || !std::isfinite(message->position[input])) {
        continue;
      }
      const auto index = static_cast<std::size_t>(std::distance(joint_names_.begin(), found));
      candidate[index] = std::clamp(
        message->position[input], joint_limits_[index].first, joint_limits_[index].second);
      seen[index] = true;
    }
    if (!std::all_of(seen.begin(), seen.end(), [](bool value) {return value;})) {
      return;
    }
    std::lock_guard<std::mutex> lock(target_mutex_);
    target_positions_ = std::move(candidate);
  }

  void OnUpdate(const gazebo::common::UpdateInfo & info)
  {
    if (!trunk_link_ || applied_positions_.empty()) {
      return;
    }
    if (info.simTime < last_update_time_) {
      last_update_time_ = info.simTime;
      ApplyVisualForwardKinematics(trunk_link_->WorldPose());
      return;
    }
    const double elapsed_s = (info.simTime - last_update_time_).Double();
    if (elapsed_s < update_period_s_) {
      return;
    }
    last_update_time_ = info.simTime;

    std::vector<double> target;
    {
      std::lock_guard<std::mutex> lock(target_mutex_);
      target = target_positions_;
    }
    bool joints_changed = false;
    for (std::size_t index = 0; index < applied_positions_.size(); ++index) {
      const bool prismatic = index >= 4;
      const double speed = prismatic ? prismatic_speed_ : revolute_speed_;
      const double max_step = speed * elapsed_s;
      const double delta = std::clamp(
        target[index] - applied_positions_[index], -max_step, max_step);
      applied_positions_[index] += delta;
      joints_changed = joints_changed || std::abs(delta) > 1e-9;
    }
    const auto trunk_pose = trunk_link_->WorldPose();
    if (joints_changed || TrunkPoseChanged(trunk_pose)) {
      ApplyVisualForwardKinematics(trunk_pose);
    }
  }

  bool TrunkPoseChanged(const ignition::math::Pose3d & pose) const
  {
    if (!visual_pose_initialized_) {
      return true;
    }
    const auto position_delta = pose.Pos() - last_trunk_pose_.Pos();
    const auto & rotation = pose.Rot();
    const auto & last_rotation = last_trunk_pose_.Rot();
    return position_delta.Length() > 1e-6 ||
           std::abs(rotation.W() - last_rotation.W()) > 1e-6 ||
           std::abs(rotation.X() - last_rotation.X()) > 1e-6 ||
           std::abs(rotation.Y() - last_rotation.Y()) > 1e-6 ||
           std::abs(rotation.Z() - last_rotation.Z()) > 1e-6;
  }

  void ApplyVisualForwardKinematics(const ignition::math::Pose3d & trunk_pose)
  {
    if (!trunk_link_ || applied_positions_.size() != joint_limits_.size()) {
      return;
    }

    const auto mount = trunk_pose *
      ignition::math::Pose3d(0.0, 0.0, 0.060, 0.0, 0.0, 0.0);
    const auto pan = mount * ignition::math::Pose3d(
      0.0, 0.0, 0.0585, 0.0, 0.0, applied_positions_[0]);
    const auto upper = pan * ignition::math::Pose3d(
      0.0, 0.0, 0.045, 0.0, applied_positions_[1], 0.0);
    const auto forearm = upper * ignition::math::Pose3d(
      -0.350, 0.0, 0.0, 0.0, applied_positions_[2], 0.0);
    const auto wrist = forearm * ignition::math::Pose3d(
      0.218, 0.0, 0.057, 0.0, applied_positions_[3], 0.0);
    const auto left_finger = wrist * ignition::math::Pose3d(
      0.2192, 0.018 + applied_positions_[4], 0.0, 0.0, 0.0, 0.0);
    const auto right_finger = wrist * ignition::math::Pose3d(
      0.2192, -0.018 - applied_positions_[5], 0.0, 0.0, 0.0, 0.0);

    const std::array<ignition::math::Pose3d, 7> poses{
      mount, pan, upper, forearm, wrist, left_finger, right_finger};
    for (std::size_t index = 0; index < arm_links_.size(); ++index) {
      // The arm is a separate kinematic presentation model. Publishing each link
      // pose cannot perturb the mobile Go2 model or its odometry.
      arm_links_[index]->SetWorldPose(poses[index], true, true);
    }
    last_trunk_pose_ = trunk_pose;
    visual_pose_initialized_ = true;
  }

  gazebo::physics::ModelPtr model_;
  gazebo::physics::ModelPtr target_model_;
  gazebo::physics::LinkPtr trunk_link_;
  std::array<gazebo::physics::LinkPtr, 7> arm_links_{};
  std::vector<std::string> joint_names_;
  std::vector<double> target_positions_;
  std::vector<double> applied_positions_;
  const std::array<std::pair<double, double>, 6> joint_limits_{{
    {-1.2, 1.2}, {-0.2, 1.2}, {-1.2, 0.3}, {-0.6, 0.6},
    {0.0, 0.045}, {0.0, 0.045}}};
  std::mutex target_mutex_;
  gazebo_ros::Node::SharedPtr node_;
  rclcpp::Subscription<sensor_msgs::msg::JointState>::SharedPtr subscription_;
  gazebo::event::ConnectionPtr update_connection_;
  gazebo::common::Time last_update_time_;
  ignition::math::Pose3d last_trunk_pose_;
  bool visual_pose_initialized_{false};
  double update_period_s_{1.0 / 60.0};
  double revolute_speed_{1.4};
  double prismatic_speed_{0.08};
};

GZ_REGISTER_MODEL_PLUGIN(D1VisualPoseController)

}  // namespace tfg_sim
