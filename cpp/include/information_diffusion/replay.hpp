#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>

namespace information_diffusion {

struct Quote {
    std::int64_t exchange_timestamp_ns;
    std::uint64_t sequence;
    std::int32_t bid_ticks;
    std::int32_t ask_ticks;
    std::int32_t bid_size;
    std::int32_t ask_size;
};

struct Event {
    std::string event_id;
    std::int64_t released_at_ns;
};

struct Sample {
    std::int64_t horizon_ms;
    bool observed;
    std::uint64_t sequence;
    std::int64_t mid_ticks_x2;
    double log_return;
};

struct AlignedPath {
    std::string event_id;
    std::uint64_t baseline_sequence;
    std::int64_t baseline_mid_ticks_x2;
    std::vector<Sample> samples;
    std::optional<std::int64_t> half_life_ms;
};

class QuoteSeries {
  public:
    explicit QuoteSeries(std::vector<Quote> quotes);

    [[nodiscard]] std::size_t size() const noexcept;

    [[nodiscard]] AlignedPath align(
        const Event& event,
        std::span<const std::int64_t> horizons_ms,
        std::int64_t freshness_ms,
        std::size_t half_life_sustain_samples,
        std::int64_t min_terminal_move_ticks_x2) const;

  private:
    [[nodiscard]] std::optional<std::size_t> strictly_before(std::int64_t target_ns) const;
    [[nodiscard]] std::optional<std::size_t> at_or_before(std::int64_t target_ns) const;

    std::vector<std::int64_t> timestamps_ns_;
    std::vector<std::uint64_t> sequences_;
    std::vector<std::int32_t> bid_ticks_;
    std::vector<std::int32_t> ask_ticks_;
    std::vector<std::int32_t> bid_sizes_;
    std::vector<std::int32_t> ask_sizes_;
};

}  // namespace information_diffusion

