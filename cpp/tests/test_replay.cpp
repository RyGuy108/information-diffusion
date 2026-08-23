#include "information_diffusion/replay.hpp"

#include <cassert>
#include <cmath>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>

namespace id = information_diffusion;

int main() {
    constexpr std::int64_t millisecond = 1'000'000;
    const id::QuoteSeries series(std::vector<id::Quote>{
        {.exchange_timestamp_ns = 999 * millisecond,
         .sequence = 1,
         .bid_ticks = 99,
         .ask_ticks = 101,
         .bid_size = 10,
         .ask_size = 10},
        {.exchange_timestamp_ns = 1000 * millisecond,
         .sequence = 2,
         .bid_ticks = 100,
         .ask_ticks = 102,
         .bid_size = 10,
         .ask_size = 10},
        {.exchange_timestamp_ns = 1100 * millisecond,
         .sequence = 3,
         .bid_ticks = 104,
         .ask_ticks = 106,
         .bid_size = 10,
         .ask_size = 10},
        {.exchange_timestamp_ns = 1250 * millisecond,
         .sequence = 4,
         .bid_ticks = 108,
         .ask_ticks = 110,
         .bid_size = 10,
         .ask_size = 10},
        {.exchange_timestamp_ns = 1500 * millisecond,
         .sequence = 5,
         .bid_ticks = 109,
         .ask_ticks = 111,
         .bid_size = 10,
         .ask_size = 10},
    });
    const std::vector<std::int64_t> horizons{0, 100, 250, 500};
    const id::AlignedPath path = series.align(
        {.event_id = "event-1", .released_at_ns = 1000 * millisecond},
        horizons,
        1000,
        2,
        1);

    assert(path.baseline_sequence == 1);
    assert(path.samples.size() == 4);
    assert(path.samples[0].sequence == 2);
    assert(path.samples[2].mid_ticks_x2 == 218);
    assert(path.half_life_ms.has_value());
    assert(*path.half_life_ms == 100);
    assert(std::abs(path.samples[0].log_return - std::log(202.0 / 200.0)) < 1e-12);

    bool stale_baseline_rejected = false;
    try {
        static_cast<void>(series.align(
            {.event_id = "event-1", .released_at_ns = 1000 * millisecond},
            horizons,
            0,
            2,
            1));
    } catch (const std::invalid_argument&) {
        stale_baseline_rejected = true;
    }
    assert(stale_baseline_rejected);

    bool invalid_horizons_rejected = false;
    try {
        const std::vector<std::int64_t> descending_horizons{100, 0};
        static_cast<void>(series.align(
            {.event_id = "event-1", .released_at_ns = 1000 * millisecond},
            descending_horizons,
            1000,
            2,
            1));
    } catch (const std::invalid_argument&) {
        invalid_horizons_rejected = true;
    }
    assert(invalid_horizons_rejected);

    bool horizon_overflow_rejected = false;
    try {
        const std::vector<std::int64_t> overflowing_horizon{
            std::numeric_limits<std::int64_t>::max()};
        static_cast<void>(series.align(
            {.event_id = "event-1", .released_at_ns = 1000 * millisecond},
            overflowing_horizon,
            1000,
            1,
            1));
    } catch (const std::invalid_argument&) {
        horizon_overflow_rejected = true;
    }
    assert(horizon_overflow_rejected);

    bool duplicate_sequence_rejected = false;
    try {
        static_cast<void>(id::QuoteSeries(std::vector<id::Quote>{
            {.exchange_timestamp_ns = 1,
             .sequence = 1,
             .bid_ticks = 99,
             .ask_ticks = 101,
             .bid_size = 10,
             .ask_size = 10},
            {.exchange_timestamp_ns = 2,
             .sequence = 1,
             .bid_ticks = 100,
             .ask_ticks = 102,
             .bid_size = 10,
             .ask_size = 10},
        }));
    } catch (const std::invalid_argument&) {
        duplicate_sequence_rejected = true;
    }
    assert(duplicate_sequence_rejected);
    return 0;
}
