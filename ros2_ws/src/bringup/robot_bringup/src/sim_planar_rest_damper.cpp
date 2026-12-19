// Simulation-only planar rest damper for the hidden differential substrate.

#include <gazebo/common/Events.hh>
#include <gazebo/common/Plugin.hh>
#include <gazebo/physics/physics.hh>
#include <gazebo_ros/node.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <ignition/math/Pose3.hh>
#include <rclcpp/rclcpp.hpp>

#include <chrono>
#include <cmath>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

namespace tfg_sim
{

class SimulationPlanarRestDamper : public gazebo::ModelPlugin
{
public:
  void Load(gazebo::physics::ModelPtr model, sdf::ElementPtr sdf) override
  {
    model_ = std::move(model);
    node_ = gazebo_ros::Node::Get(sdf);
    command_timeout_s_ = sdf->Get<double>("command_timeout_s", 0.50).first;
    settle_delay_s_ = sdf->Get<double>("settle_delay_s", 0.50).first;
    linear_epsilon_ = sdf->Get<double>("linear_epsilon", 1e-6).first;
    angular_epsilon_ = sdf->Get<double>("angular_epsilon", 1e-6).first;

    if (sdf->HasElement("wheel_joint")) {
      auto joint_element = sdf->GetElement("wheel_joint");
      while (joint_element) {
        const auto name = joint_element->Get<std::string>();
        auto joint = model_->GetJoint(name);
        if (!joint) {
          RCLCPP_ERROR(
            node_->get_logger(), "Planar rest damper wheel joint '%s' is missing",
            name.c_str());
          return;
        }
        wheel_joints_.push_back(std::move(joint));
        joint_element = joint_element->GetNextElement("wheel_joint");
      }
    }

    const auto qos = rclcpp::QoS(rclcpp::KeepLast(1)).best_effort();
    subscription_ = node_->create_subscription<geometry_msgs::msg::Twist>(
      "base_command", qos,
      std::bind(&SimulationPlanarRestDamper::OnCommand, this, std::placeholders::_1));
    update_connection_ = gazebo::event::Events::ConnectWorldUpdateBegin(
      std::bind(&SimulationPlanarRestDamper::OnUpdate, this, std::placeholders::_1));

    RCLCPP_INFO(
      node_->get_logger(),
      "Simulation planar rest damper ready; x/y/yaw latch activates only after settling");
  }

private:
  void OnCommand(const geometry_msgs::msg::Twist::SharedPtr message)
  {
    const bool moving =
      std::hypot(message->linear.x, message->linear.y) > linear_epsilon_ ||
      std::abs(message->angular.z) > angular_epsilon_;
    std::lock_guard<std::mutex> lock(command_mutex_);
    motion_command_active_ = moving;
    if (moving) {
      last_motion_command_ = std::chrono::steady_clock::now();
    }
  }

  void OnUpdate(const gazebo::common::UpdateInfo &)
  {
    bool allow_motion = false;
    {
      std::lock_guard<std::mutex> lock(command_mutex_);
      const auto age_s = std::chrono::duration<double>(
        std::chrono::steady_clock::now() - last_motion_command_).count();
      allow_motion = motion_command_active_ && age_s <= command_timeout_s_;
    }
    if (allow_motion) {
      rest_pose_valid_ = false;
      rest_candidate_valid_ = false;
      return;
    }

    const auto now = std::chrono::steady_clock::now();
    if (!rest_candidate_valid_) {
      rest_candidate_started_ = now;
      rest_candidate_valid_ = true;
    }

    auto linear = model_->WorldLinearVel();
    if (std::hypot(linear.X(), linear.Y()) > linear_epsilon_) {
      linear.X(0.0);
      linear.Y(0.0);
      model_->SetLinearVel(linear);
    }

    auto angular = model_->WorldAngularVel();
    if (std::abs(angular.Z()) > angular_epsilon_) {
      angular.Z(0.0);
      model_->SetAngularVel(angular);
    }
    for (const auto & joint : wheel_joints_) {
      if (std::abs(joint->GetVelocity(0)) > angular_epsilon_) {
        joint->SetVelocity(0, 0.0);
      }
    }
    const auto settling_s = std::chrono::duration<double>(
      now - rest_candidate_started_).count();
    if (!rest_pose_valid_ && settling_s >= settle_delay_s_) {
      rest_pose_ = model_->WorldPose();
      rest_pose_valid_ = true;
    }
    if (rest_pose_valid_) {
      const auto current = model_->WorldPose();
      const auto current_rpy = current.Rot().Euler();
      const auto rest_rpy = rest_pose_.Rot().Euler();
      const double yaw_error = std::remainder(
        current_rpy.Z() - rest_rpy.Z(), 6.28318530717958647692);
      const bool planar_drift =
        std::abs(current.Pos().X() - rest_pose_.Pos().X()) > linear_epsilon_ ||
        std::abs(current.Pos().Y() - rest_pose_.Pos().Y()) > linear_epsilon_ ||
        std::abs(yaw_error) > angular_epsilon_;
      if (planar_drift) {
        // Preserve the physically settled z/roll/pitch. Only the planar pose is
        // latched, and only while no recent safe command permits motion.
        const ignition::math::Pose3d anchored(
          rest_pose_.Pos().X(), rest_pose_.Pos().Y(), current.Pos().Z(),
          current_rpy.X(), current_rpy.Y(), rest_rpy.Z());
        model_->SetWorldPose(anchored, true, true);
      }
    }
  }

  gazebo::physics::ModelPtr model_;
  std::vector<gazebo::physics::JointPtr> wheel_joints_;
  gazebo_ros::Node::SharedPtr node_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr subscription_;
  gazebo::event::ConnectionPtr update_connection_;
  std::mutex command_mutex_;
  std::chrono::steady_clock::time_point last_motion_command_{};
  bool motion_command_active_{false};
  ignition::math::Pose3d rest_pose_;
  bool rest_pose_valid_{false};
  bool rest_candidate_valid_{false};
  std::chrono::steady_clock::time_point rest_candidate_started_{};
  double command_timeout_s_{0.50};
  double settle_delay_s_{0.50};
  double linear_epsilon_{1e-6};
  double angular_epsilon_{1e-6};
};

GZ_REGISTER_MODEL_PLUGIN(SimulationPlanarRestDamper)

}  // namespace tfg_sim
