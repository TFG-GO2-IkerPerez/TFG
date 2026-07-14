#include <chrono>
#include <cstdint>
#include <iostream>
#include <memory>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <opencv2/imgcodecs.hpp>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "std_msgs/msg/string.hpp"
#include "unitree_go/msg/go2_front_video_data.hpp"

namespace
{

constexpr int64_t kDefaultMaxPayloadBytes = 4LL * 1024LL * 1024LL;
constexpr int64_t kDefaultMaxWidth = 1920;
constexpr int64_t kDefaultMaxHeight = 1080;
constexpr int64_t kDefaultMaxFramePixels = kDefaultMaxWidth * kDefaultMaxHeight;

struct PayloadSelection
{
  int quality{0};
  const std::vector<uint8_t> * payload{nullptr};
};

struct ImageDimensions
{
  int width{0};
  int height{0};
};

PayloadSelection select_payload(
  const unitree_go::msg::Go2FrontVideoData & msg,
  int preferred_quality)
{
  const auto pick = [&](int quality) -> PayloadSelection {
      if (quality == 720 && !msg.video720p.empty()) {
        return {quality, &msg.video720p};
      }
      if (quality == 360 && !msg.video360p.empty()) {
        return {quality, &msg.video360p};
      }
      if (quality == 180 && !msg.video180p.empty()) {
        return {quality, &msg.video180p};
      }
      return {};
    };

  auto selected = pick(preferred_quality);
  if (selected.payload != nullptr) {
    return selected;
  }

  for (const auto & fallback : {720, 360, 180}) {
    selected = pick(fallback);
    if (selected.payload != nullptr) {
      return selected;
    }
  }

  return {};
}

bool is_start_of_frame_marker(uint8_t marker)
{
  switch (marker) {
    case 0xC0:
    case 0xC1:
    case 0xC2:
    case 0xC3:
    case 0xC5:
    case 0xC6:
    case 0xC7:
    case 0xC9:
    case 0xCA:
    case 0xCB:
    case 0xCD:
    case 0xCE:
    case 0xCF:
      return true;
    default:
      return false;
  }
}

std::optional<ImageDimensions> read_jpeg_dimensions(const std::vector<uint8_t> & payload)
{
  if (payload.size() < 4U || payload[0] != 0xFFU || payload[1] != 0xD8U) {
    return std::nullopt;
  }

  std::size_t cursor = 2U;
  while (cursor < payload.size()) {
    while (cursor < payload.size() && payload[cursor] != 0xFFU) {
      ++cursor;
    }
    while (cursor < payload.size() && payload[cursor] == 0xFFU) {
      ++cursor;
    }
    if (cursor >= payload.size()) {
      return std::nullopt;
    }

    const uint8_t marker = payload[cursor++];
    if (marker == 0x00U || marker == 0xD8U || marker == 0xD9U || marker == 0x01U ||
      (marker >= 0xD0U && marker <= 0xD7U))
    {
      continue;
    }
    if (marker == 0xDAU) {
      break;
    }
    if (cursor + 1U >= payload.size()) {
      return std::nullopt;
    }

    const std::size_t segment_size =
      (static_cast<std::size_t>(payload[cursor]) << 8U) | payload[cursor + 1U];
    if (segment_size < 2U || segment_size > payload.size() - cursor) {
      return std::nullopt;
    }
    if (is_start_of_frame_marker(marker)) {
      if (segment_size < 8U) {
        return std::nullopt;
      }
      const int height =
        (static_cast<int>(payload[cursor + 3U]) << 8U) | payload[cursor + 4U];
      const int width =
        (static_cast<int>(payload[cursor + 5U]) << 8U) | payload[cursor + 6U];
      if (width <= 0 || height <= 0) {
        return std::nullopt;
      }
      return ImageDimensions{width, height};
    }
    cursor += segment_size;
  }
  return std::nullopt;
}

std::string json_escape(const std::string & value)
{
  std::string escaped;
  escaped.reserve(value.size());
  for (const char character : value) {
    switch (character) {
      case '\\':
        escaped += "\\\\";
        break;
      case '"':
        escaped += "\\\"";
        break;
      case '\n':
        escaped += "\\n";
        break;
      case '\r':
        escaped += "\\r";
        break;
      case '\t':
        escaped += "\\t";
        break;
      default:
        if (static_cast<unsigned char>(character) < 0x20U) {
          escaped += '?';
        } else {
          escaped += character;
        }
    }
  }
  return escaped;
}

}  // namespace

class Go2FrontVideoRelay : public rclcpp::Node
{
public:
  Go2FrontVideoRelay()
  : Node("go2_front_video_relay"),
    frames_published_(0),
    source_messages_(0),
    rejected_payloads_(0),
    decode_failures_(0)
  {
    source_topic_ = declare_parameter<std::string>("source_topic", "/frontvideostream");
    image_topic_ = declare_parameter<std::string>("image_topic", "/go2/front_camera/image_raw");
    health_topic_ = declare_parameter<std::string>("health_topic", "/go2/front_camera/health");
    frame_id_ = declare_parameter<std::string>("frame_id", "");
    preferred_quality_ = declare_parameter<int>("preferred_quality", 720);
    const auto max_payload_bytes = declare_parameter<int64_t>(
      "max_payload_bytes", kDefaultMaxPayloadBytes);
    const auto max_width = declare_parameter<int64_t>("max_width", kDefaultMaxWidth);
    const auto max_height = declare_parameter<int64_t>("max_height", kDefaultMaxHeight);
    const auto max_frame_pixels = declare_parameter<int64_t>(
      "max_frame_pixels", kDefaultMaxFramePixels);
    const auto watchdog_timeout_ms = declare_parameter<int64_t>("watchdog_timeout_ms", 5000);

    if (preferred_quality_ != 720 && preferred_quality_ != 360 && preferred_quality_ != 180) {
      throw std::invalid_argument("preferred_quality must be one of 720, 360 or 180");
    }
    if (max_payload_bytes <= 0 || max_payload_bytes > 32LL * 1024LL * 1024LL) {
      throw std::invalid_argument("max_payload_bytes must be between 1 and 33554432");
    }
    if (max_width <= 0 || max_width > 4096 || max_height <= 0 || max_height > 4096) {
      throw std::invalid_argument("max_width and max_height must be between 1 and 4096");
    }
    if (max_frame_pixels <= 0 || max_frame_pixels > 16LL * 1024LL * 1024LL) {
      throw std::invalid_argument("max_frame_pixels must be between 1 and 16777216");
    }
    if (watchdog_timeout_ms < 100 || watchdog_timeout_ms > 60000) {
      throw std::invalid_argument("watchdog_timeout_ms must be between 100 and 60000");
    }
    max_payload_bytes_ = static_cast<std::size_t>(max_payload_bytes);
    max_width_ = static_cast<int>(max_width);
    max_height_ = static_cast<int>(max_height);
    max_frame_pixels_ = static_cast<uint64_t>(max_frame_pixels);
    watchdog_timeout_ = std::chrono::milliseconds(watchdog_timeout_ms);

    auto sensor_qos = rclcpp::SensorDataQoS();
    sensor_qos.keep_last(1);
    image_publisher_ = create_publisher<sensor_msgs::msg::Image>(image_topic_, sensor_qos);
    health_publisher_ = create_publisher<std_msgs::msg::String>(
      health_topic_, rclcpp::QoS(rclcpp::KeepLast(1)).reliable().transient_local());

    subscription_ = create_subscription<unitree_go::msg::Go2FrontVideoData>(
      source_topic_,
      sensor_qos,
      std::bind(&Go2FrontVideoRelay::handle_frame, this, std::placeholders::_1));
    watchdog_timer_ = create_wall_timer(
      std::chrono::seconds(1), std::bind(&Go2FrontVideoRelay::publish_health, this));

    RCLCPP_INFO(
      get_logger(),
      "Ruta video: %s -> relay -> %s; health: %s",
      source_topic_.c_str(),
      image_topic_.c_str(),
      health_topic_.c_str());
    if (frame_id_.empty()) {
      RCLCPP_WARN(
        get_logger(),
        "frame_id no configurado: se publican imagenes 2D sin metadatos de calibracion ni TF inventados");
    }
    RCLCPP_INFO(
      get_logger(),
      "Header stamp usa la recepcion del relay: Go2FrontVideoData no expone timestamp de captura");
    publish_health();
  }

private:
  void publish_health()
  {
    const auto steady_now = std::chrono::steady_clock::now();
    const auto age_milliseconds = [&steady_now](
      bool available,
      const std::chrono::steady_clock::time_point & observed_at) -> int64_t
      {
        if (!available) {
          return -1;
        }
        return std::chrono::duration_cast<std::chrono::milliseconds>(steady_now - observed_at).count();
      };
    const auto source_age_ms = age_milliseconds(has_source_message_, last_source_message_at_);
    const auto image_age_ms = age_milliseconds(has_image_, last_image_at_);
    const bool source_recent = source_age_ms >= 0 && source_age_ms <= watchdog_timeout_.count();
    const bool image_recent = image_age_ms >= 0 && image_age_ms <= watchdog_timeout_.count();
    const std::string status = image_recent ? "ok" : (source_recent ? "degraded" : "stale");

    std::ostringstream payload;
    payload << "{\"status\":\"" << status << "\","
      << "\"source_topic\":\"" << json_escape(source_topic_) << "\","
      << "\"image_topic\":\"" << json_escape(image_topic_) << "\","
      << "\"timestamp_basis\":\"host_relay_receive_time_no_camera_capture_timestamp\","
      << "\"source_age_ms\":" << source_age_ms << ","
      << "\"image_age_ms\":" << image_age_ms << ","
      << "\"last_image_relay_stamp_ns\":" << last_image_relay_stamp_ns_ << ","
      << "\"source_messages\":" << source_messages_ << ","
      << "\"frames_published\":" << frames_published_ << ","
      << "\"rejected_payloads\":" << rejected_payloads_ << ","
      << "\"decode_failures\":" << decode_failures_ << ","
      << "\"max_payload_bytes\":" << max_payload_bytes_ << ","
      << "\"max_width\":" << max_width_ << ","
      << "\"max_height\":" << max_height_ << ","
      << "\"max_frame_pixels\":" << max_frame_pixels_ << "}";
    std_msgs::msg::String health_msg;
    health_msg.data = payload.str();
    health_publisher_->publish(health_msg);
  }

  void reject_payload(const std::string & reason, std::size_t payload_size)
  {
    ++rejected_payloads_;
    RCLCPP_WARN_THROTTLE(
      get_logger(),
      *get_clock(),
      2000,
      "Frame descartado (%s, %zu bytes)",
      reason.c_str(),
      payload_size);
    publish_health();
  }

  void handle_frame(const unitree_go::msg::Go2FrontVideoData & msg)
  {
    const auto relay_stamp = now();
    last_source_message_at_ = std::chrono::steady_clock::now();
    has_source_message_ = true;
    ++source_messages_;
    const auto selected = select_payload(msg, preferred_quality_);
    if (selected.payload == nullptr) {
      reject_payload("sin payload JPEG util", 0U);
      return;
    }

    const auto & payload = *selected.payload;
    if (payload.size() > max_payload_bytes_) {
      reject_payload("payload supera max_payload_bytes", payload.size());
      return;
    }
    const auto dimensions = read_jpeg_dimensions(payload);
    if (!dimensions.has_value()) {
      reject_payload("cabecera JPEG invalida o dimensiones ausentes", payload.size());
      return;
    }
    const auto pixel_count =
      static_cast<uint64_t>(dimensions->width) * static_cast<uint64_t>(dimensions->height);
    if (dimensions->width > max_width_ || dimensions->height > max_height_ ||
      pixel_count > max_frame_pixels_)
    {
      reject_payload("dimensiones JPEG fuera de limite", payload.size());
      return;
    }

    cv::Mat buffer(1, static_cast<int>(payload.size()), CV_8UC1, const_cast<uint8_t *>(payload.data()));
    cv::Mat frame = cv::imdecode(buffer, cv::IMREAD_COLOR);
    if (frame.empty()) {
      ++decode_failures_;
      reject_payload("OpenCV no pudo decodificar JPEG", payload.size());
      return;
    }
    if (frame.cols != dimensions->width || frame.rows != dimensions->height ||
      frame.type() != CV_8UC3)
    {
      ++decode_failures_;
      reject_payload("JPEG decodificado no coincide con cabecera BGR8", payload.size());
      return;
    }

    sensor_msgs::msg::Image image_msg;
    // The vendor message has no capture time, so this is intentionally relay receipt time.
    image_msg.header.stamp = relay_stamp;
    image_msg.header.frame_id = frame_id_;
    image_msg.height = static_cast<uint32_t>(frame.rows);
    image_msg.width = static_cast<uint32_t>(frame.cols);
    image_msg.encoding = "bgr8";
    image_msg.is_bigendian = false;
    image_msg.step = static_cast<sensor_msgs::msg::Image::_step_type>(frame.step);
    image_msg.data.assign(frame.datastart, frame.dataend);
    image_publisher_->publish(image_msg);

    ++frames_published_;
    last_image_at_ = std::chrono::steady_clock::now();
    has_image_ = true;
    last_image_relay_stamp_ns_ = relay_stamp.nanoseconds();
    publish_health();
    if (frames_published_ == 1) {
      RCLCPP_INFO(
        get_logger(),
        "Primera imagen publicada en %s desde %s (%ux%u, calidad %dp)",
        image_topic_.c_str(),
        source_topic_.c_str(),
        image_msg.width,
        image_msg.height,
        selected.quality);
    } else if (frames_published_ % 30 == 0) {
      RCLCPP_INFO(
        get_logger(),
        "Imagenes publicadas: %zu",
        frames_published_);
    }
  }

  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr image_publisher_;
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr health_publisher_;
  rclcpp::Subscription<unitree_go::msg::Go2FrontVideoData>::SharedPtr subscription_;
  rclcpp::TimerBase::SharedPtr watchdog_timer_;

  std::string source_topic_;
  std::string image_topic_;
  std::string health_topic_;
  std::string frame_id_;
  int preferred_quality_;
  std::size_t max_payload_bytes_;
  int max_width_;
  int max_height_;
  uint64_t max_frame_pixels_;
  std::chrono::milliseconds watchdog_timeout_{5000};
  std::chrono::steady_clock::time_point last_source_message_at_{};
  std::chrono::steady_clock::time_point last_image_at_{};
  bool has_source_message_{false};
  bool has_image_{false};
  int64_t last_image_relay_stamp_ns_{0};
  std::size_t frames_published_;
  std::size_t source_messages_;
  std::size_t rejected_payloads_;
  std::size_t decode_failures_;
};

int main(int argc, char ** argv)
{
  try {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<Go2FrontVideoRelay>();
    rclcpp::spin(node);
    rclcpp::shutdown();
    return 0;
  } catch (const std::exception & ex) {
    std::cerr << "[go2_front_video_relay] exception: " << ex.what() << std::endl;
    return 1;
  } catch (...) {
    std::cerr << "[go2_front_video_relay] unknown exception" << std::endl;
    return 1;
  }
}
