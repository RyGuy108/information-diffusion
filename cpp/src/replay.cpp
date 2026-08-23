#include "information_diffusion/replay.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <unordered_set>
#include <utility>

namespace information_diffusion {
namespace {

constexpr std::int64_t kNanosecondsPerMillisecond = 1'000'000;

std::int64_t checked_milliseconds_to_nanoseconds(const std::int64_t milliseconds) {
    if (milliseconds < 0 ||
        milliseconds > std::numeric_limits<std::int64_t>::max() / kNanosecondsPerMillisecond) {
        throw std::invalid_argument("millisecond value is negative or overflows nanoseconds");
    }
    return milliseconds * kNanosecondsPerMillisecond;
}

std::int64_t checked_add(const std::int64_t timestamp_ns, const std::int64_t delta_ns) {
    if (delta_ns < 0 || timestamp_ns > std::numeric_limits<std::int64_t>::max() - delta_ns) {
        throw std::invalid_argument("timestamp plus horizon overflows nanoseconds");
    }
    return timestamp_ns + delta_ns;
}

bool age_exceeds(
    const std::int64_t later_ns,
    const std::int64_t earlier_ns,
    const std::int64_t limit_ns) {
    if (later_ns < earlier_ns) {
        throw std::logic_error("quote age requires ordered timestamps");
    }
    const auto age = static_cast<std::uint64_t>(later_ns) -
                     static_cast<std::uint64_t>(earlier_ns);
    return age > static_cast<std::uint64_t>(limit_ns);
}

}  // namespace

QuoteSeries::QuoteSeries(std::vector<Quote> quotes) {
    if (quotes.empty()) {
        throw std::invalid_argument("quote series must be non-empty");
    }
    std::sort(quotes.begin(), quotes.end(), [](const Quote& left, const Quote& right) {
        return std::pair{left.exchange_timestamp_ns, left.sequence} <
               std::pair{right.exchange_timestamp_ns, right.sequence};
    });

    std::unordered_set<std::uint64_t> seen_sequences;
    seen_sequences.reserve(quotes.size());
    timestamps_ns_.reserve(quotes.size());
    sequences_.reserve(quotes.size());
    bid_ticks_.reserve(quotes.size());
    ask_ticks_.reserve(quotes.size());
    bid_sizes_.reserve(quotes.size());
    ask_sizes_.reserve(quotes.size());
    std::optional<std::pair<std::int64_t, std::uint64_t>> previous_key;
    for (const Quote& quote : quotes) {
        if (quote.bid_ticks <= 0 || quote.ask_ticks <= 0 || quote.bid_ticks > quote.ask_ticks) {
            throw std::invalid_argument("quote prices must be positive and not crossed");
        }
        if (quote.bid_size <= 0 || quote.ask_size <= 0) {
            throw std::invalid_argument("quote sizes must be positive");
        }
        const auto key = std::pair{quote.exchange_timestamp_ns, quote.sequence};
        if (previous_key.has_value() && key <= *previous_key) {
            throw std::invalid_argument("quote keys must be unique after sorting");
        }
        if (!seen_sequences.insert(quote.sequence).second) {
            throw std::invalid_argument("quote sequences must be unique");
        }
        previous_key = key;
        timestamps_ns_.push_back(quote.exchange_timestamp_ns);
        sequences_.push_back(quote.sequence);
        bid_ticks_.push_back(quote.bid_ticks);
        ask_ticks_.push_back(quote.ask_ticks);
        bid_sizes_.push_back(quote.bid_size);
        ask_sizes_.push_back(quote.ask_size);
    }
}

std::size_t QuoteSeries::size() const noexcept { return timestamps_ns_.size(); }

std::optional<std::size_t> QuoteSeries::strictly_before(const std::int64_t target_ns) const {
    const auto iterator = std::lower_bound(timestamps_ns_.begin(), timestamps_ns_.end(), target_ns);
    if (iterator == timestamps_ns_.begin()) {
        return std::nullopt;
    }
    return static_cast<std::size_t>(std::distance(timestamps_ns_.begin(), iterator) - 1);
}

std::optional<std::size_t> QuoteSeries::at_or_before(const std::int64_t target_ns) const {
    const auto iterator = std::upper_bound(timestamps_ns_.begin(), timestamps_ns_.end(), target_ns);
    if (iterator == timestamps_ns_.begin()) {
        return std::nullopt;
    }
    return static_cast<std::size_t>(std::distance(timestamps_ns_.begin(), iterator) - 1);
}

AlignedPath QuoteSeries::align(
    const Event& event,
    const std::span<const std::int64_t> horizons_ms,
    const std::int64_t freshness_ms,
    const std::size_t half_life_sustain_samples,
    const std::int64_t min_terminal_move_ticks_x2) const {
    if (event.event_id.empty()) {
        throw std::invalid_argument("event_id must be non-empty");
    }
    if (horizons_ms.empty() ||
        !std::is_sorted(horizons_ms.begin(), horizons_ms.end()) ||
        std::adjacent_find(horizons_ms.begin(), horizons_ms.end()) != horizons_ms.end()) {
        throw std::invalid_argument("horizons must be non-empty, unique, and increasing");
    }
    if (half_life_sustain_samples == 0 || min_terminal_move_ticks_x2 <= 0) {
        throw std::invalid_argument("half-life settings must be positive");
    }
    const std::int64_t freshness_ns = checked_milliseconds_to_nanoseconds(freshness_ms);
    const auto baseline_index = strictly_before(event.released_at_ns);
    if (!baseline_index.has_value()) {
        throw std::invalid_argument("missing baseline quote");
    }
    if (age_exceeds(event.released_at_ns, timestamps_ns_[*baseline_index], freshness_ns)) {
        throw std::invalid_argument("stale baseline quote");
    }
    const std::int64_t baseline_mid =
        static_cast<std::int64_t>(bid_ticks_[*baseline_index]) + ask_ticks_[*baseline_index];

    AlignedPath path{
        .event_id = event.event_id,
        .baseline_sequence = sequences_[*baseline_index],
        .baseline_mid_ticks_x2 = baseline_mid,
        .samples = {},
        .half_life_ms = std::nullopt,
    };
    path.samples.reserve(horizons_ms.size());
    for (const std::int64_t horizon_ms : horizons_ms) {
        const std::int64_t target_ns = checked_add(
            event.released_at_ns,
            checked_milliseconds_to_nanoseconds(horizon_ms));
        const auto quote_index = at_or_before(target_ns);
        if (!quote_index.has_value() || timestamps_ns_[*quote_index] < timestamps_ns_[*baseline_index] ||
            age_exceeds(target_ns, timestamps_ns_[*quote_index], freshness_ns)) {
            path.samples.push_back(Sample{
                .horizon_ms = horizon_ms,
                .observed = false,
                .sequence = 0,
                .mid_ticks_x2 = 0,
                .log_return = 0.0,
            });
            continue;
        }
        const std::int64_t mid =
            static_cast<std::int64_t>(bid_ticks_[*quote_index]) + ask_ticks_[*quote_index];
        path.samples.push_back(Sample{
            .horizon_ms = horizon_ms,
            .observed = true,
            .sequence = sequences_[*quote_index],
            .mid_ticks_x2 = mid,
            .log_return = std::log(static_cast<double>(mid) / static_cast<double>(baseline_mid)),
        });
    }

    const Sample& terminal = path.samples.back();
    if (!terminal.observed) {
        return path;
    }
    const std::int64_t total_move = std::abs(terminal.mid_ticks_x2 - baseline_mid);
    if (total_move < min_terminal_move_ticks_x2) {
        return path;
    }
    for (std::size_t start = 0; start + half_life_sustain_samples <= path.samples.size(); ++start) {
        bool sustained = true;
        for (std::size_t offset = 0; offset < half_life_sustain_samples; ++offset) {
            const Sample& sample = path.samples[start + offset];
            sustained = sustained && sample.observed &&
                        std::abs(terminal.mid_ticks_x2 - sample.mid_ticks_x2) * 2 <= total_move;
        }
        if (sustained) {
            path.half_life_ms = path.samples[start].horizon_ms;
            break;
        }
    }
    return path;
}

}  // namespace information_diffusion
