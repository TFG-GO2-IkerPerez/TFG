#include <chrono>
#include <iostream>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include <opencv2/imgcodecs.hpp>

#include "geometry_msgs/msg/transform_stamped.hpp"
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "tf2_ros/static_transform_broadcaster.h"
#include "unitree_go/msg/go2_front_video_data.hpp"

namespace
{

std::pair<int, std::vector<uint8_t>> select_payload(
  const unitree_go::msg::Go2FrontVideoData & msg,
  int preferred_quality)
{
  const auto pick = [&](int quality) -> std::pair<int, std::vector<uint8_t>> {
      if (quality == 720 && !msg.video720p.empty()) {
        return {quality, msg.video720p};
      }
      if (quality == 360 && !msg.video360p.empty()) {
        return {quality, msg.video360p};
      }
      if (quality == 180 && !msg.video180p.empty()) {
        return {quality, msg.video180p};
      }
      return {0, {}};
    };

  auto selected = pick(preferred_quality);
  if (!selected.second.empty()) {
    return selected;
  }

  for (const auto & fallback : {720, 360, 180}) {
    selected = pick(fallback);
    if (!selected.second.empty()) {
      return selected;
    }
  }

  return {0, {}};
}

}  // namespace

class Go2FrontVideoRelay : public rclcpp::Node
{
public:
  Go2FrontVideoRelay()
  : Node("go2_front_video_relay"),
    static_broadcaster_(std::make_shared<tf2_ros::StaticTransformBroadcaster>(this)),
    frames_published_(0)
  {
    std::cerr << "[go2_front_video_relay] constructor start" << std::endl;
    source_topic_ = declare_parameter<std::string>("source_topic", "/frontvideostream");
    image_topic_ = declare_parameter<std::string>("image_topic", "/go2/front_camera/image_raw");
    frame_id_ = declare_parameter<std::string>("frame_id", "go2_front_camera");
    fixed_frame_ = declare_parameter<std::string>("fixed_frame", "go2_front_camera_anchor");
    preferred_quality_ = declare_parameter<int>("preferred_quality", 720);

    image_publisher_ = create_publisher<sensor_msgs::msg::Image>(image_topic_, 10);
    publish_static_tf();

    auto qos = rclcpp::QoS(rclcpp::KeepLast(5)).reliable().durability_volatile();
    subscription_ = create_subscription<unitree_go::msg::Go2FrontVideoData>(
      source_topic_,
      qos,
      std::bind(&Go2FrontVideoRelay::handle_frame, this, std::placeholders::_1));

    RCLCPP_INFO(
      get_logger(),
      "Escuchando %s y publicando %s",
      source_topic_.c_str(),
      image_topic_.c_str());
    std::cerr << "[go2_front_video_relay] constructor ready" << std::endl;
  }

private:
  void publish_static_tf()
  {
    geometry_msgs::msg::TransformStamped tf_msg;
    tf_msg.header.stamp = now();
    tf_msg.header.frame_id = fixed_frame_;
    tf_msg.child_frame_id = frame_id_;
    tf_msg.transform.rotation.w = 1.0;
    static_broadcaster_->sendTransform(tf_msg);
  }

  void handle_frame(const unitree_go::msg::Go2FrontVideoData & msg)
  {
    std::cerr
      << "[go2_front_video_relay] callback "
      << " size720=" << msg.video720p.size()
      << " size360=" << msg.video360p.size()
      << " size180=" << msg.video180p.size()
      << std::endl;
    const auto selected = select_payload(msg, preferred_quality_);
    if (selected.second.empty()) {
      RCLCPP_WARN_THROTTLE(
        get_logger(),
        *get_clock(),
        2000,
        "Frame recibido sin payload util en %s",
        source_topic_.c_str());
      return;
    }

    const auto & payload = selected.second;
    cv::Mat buffer(1, static_cast<int>(payload.size()), CV_8UC1, const_cast<uint8_t *>(payload.data()));
    cv::Mat frame = cv::imdecode(buffer, cv::IMREAD_COLOR);
    if (frame.empty()) {
      std::cerr
        << "[go2_front_video_relay] decode failed quality=" << selected.first
        << " bytes=" << payload.size() << std::endl;
      RCLCPP_WARN_THROTTLE(
        get_logger(),
        *get_clock(),
        2000,
        "OpenCV no pudo decodificar JPEG (%dp, %zu bytes)",
        selected.first,
        payload.size());
      return;
    }

    sensor_msgs::msg::Image image_msg;
    image_msg.header.stamp = now();
    image_msg.header.frame_id = frame_id_;
    image_msg.height = static_cast<uint32_t>(frame.rows);
    image_msg.width = static_cast<uint32_t>(frame.cols);
    image_msg.encoding = "bgr8";
    image_msg.is_bigendian = false;
    image_msg.step = static_cast<sensor_msgs::msg::Image::_step_type>(frame.step);
    image_msg.data.assign(frame.datastart, frame.dataend);
    image_publisher_->publish(image_msg);

    ++frames_published_;
    if (frames_published_ == 1) {
      RCLCPP_INFO(
        get_logger(),
        "Primera imagen publicada en %s desde %s (%ux%u, calidad %dp)",
        image_topic_.c_str(),
        source_topic_.c_str(),
        image_msg.width,
        image_msg.height,
        selected.first);
    } else if (frames_published_ % 30 == 0) {
      RCLCPP_INFO(
        get_logger(),
        "Imagenes publicadas: %zu",
        frames_published_);
    }
  }

  std::shared_ptr<tf2_ros::StaticTransformBroadcaster> static_broadcaster_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr image_publisher_;
  rclcpp::Subscription<unitree_go::msg::Go2FrontVideoData>::SharedPtr subscription_;

  std::string source_topic_;
  std::string image_topic_;
  std::string frame_id_;
  std::string fixed_frame_;
  int preferred_quality_;
  std::size_t frames_published_;
};

int main(int argc, char ** argv)
{
  try {
    std::cerr << "[go2_front_video_relay] main start" << std::endl;
    rclcpp::init(argc, argv);
    auto node = std::make_shared<Go2FrontVideoRelay>();
    rclcpp::spin(node);
    rclcpp::shutdown();
    std::cerr << "[go2_front_video_relay] main stop" << std::endl;
    return 0;
  } catch (const std::exception & ex) {
    std::cerr << "[go2_front_video_relay] exception: " << ex.what() << std::endl;
    return 1;
  } catch (...) {
    std::cerr << "[go2_front_video_relay] unknown exception" << std::endl;
    return 1;
  }
}
