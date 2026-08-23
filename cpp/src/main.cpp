#include "information_diffusion/replay.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace id = information_diffusion;

namespace {

std::vector<std::string> split(const std::string& line) {
    std::vector<std::string> fields;
    std::stringstream stream(line);
    std::string field;
    while (std::getline(stream, field, ',')) {
        fields.push_back(field);
    }
    return fields;
}

std::vector<std::int64_t> parse_horizons(const std::string& value) {
    std::vector<std::int64_t> horizons;
    for (const std::string& field : split(value)) {
        horizons.push_back(std::stoll(field));
    }
    return horizons;
}

std::vector<id::Quote> load_quotes(const std::string& path) {
    std::ifstream source(path);
    if (!source) {
        throw std::runtime_error("cannot open quote file: " + path);
    }
    std::string line;
    std::getline(source, line);
    if (line != "exchange_timestamp_ns,sequence,bid_ticks,ask_ticks,bid_size,ask_size") {
        throw std::runtime_error("invalid numeric quote header");
    }
    std::vector<id::Quote> quotes;
    while (std::getline(source, line)) {
        const auto fields = split(line);
        if (fields.size() != 6) {
            throw std::runtime_error("invalid numeric quote row");
        }
        quotes.push_back(id::Quote{
            .exchange_timestamp_ns = std::stoll(fields[0]),
            .sequence = std::stoull(fields[1]),
            .bid_ticks = static_cast<std::int32_t>(std::stol(fields[2])),
            .ask_ticks = static_cast<std::int32_t>(std::stol(fields[3])),
            .bid_size = static_cast<std::int32_t>(std::stol(fields[4])),
            .ask_size = static_cast<std::int32_t>(std::stol(fields[5])),
        });
    }
    return quotes;
}

std::vector<id::Event> load_events(const std::string& path) {
    std::ifstream source(path);
    if (!source) {
        throw std::runtime_error("cannot open event file: " + path);
    }
    std::string line;
    std::getline(source, line);
    if (line != "event_id,released_at_ns") {
        throw std::runtime_error("invalid numeric event header");
    }
    std::vector<id::Event> events;
    while (std::getline(source, line)) {
        const auto fields = split(line);
        if (fields.size() != 2 || fields[0].empty()) {
            throw std::runtime_error("invalid numeric event row");
        }
        events.push_back(id::Event{.event_id = fields[0], .released_at_ns = std::stoll(fields[1])});
    }
    return events;
}

int align_command(const int argc, char** argv) {
    if (argc != 9) {
        throw std::invalid_argument(
            "align usage: replay_cli align QUOTES EVENTS HORIZONS FRESHNESS_MS SUSTAIN MIN_MOVE OUTPUT");
    }
    const auto quotes = load_quotes(argv[2]);
    const auto events = load_events(argv[3]);
    const auto horizons = parse_horizons(argv[4]);
    const std::int64_t freshness_ms = std::stoll(argv[5]);
    const std::size_t sustain = std::stoull(argv[6]);
    const std::int64_t min_move = std::stoll(argv[7]);
    std::ofstream output(argv[8]);
    if (!output) {
        throw std::runtime_error("cannot open alignment output");
    }
    const id::QuoteSeries series(quotes);
    output << "event_id,baseline_sequence,half_life_ms,horizon_ms,observed,sequence,mid_ticks_x2\n";
    for (const id::Event& event : events) {
        const id::AlignedPath path =
            series.align(event, horizons, freshness_ms, sustain, min_move);
        for (const id::Sample& sample : path.samples) {
            output << path.event_id << ',' << path.baseline_sequence << ',';
            if (path.half_life_ms.has_value()) {
                output << *path.half_life_ms;
            }
            output << ',' << sample.horizon_ms << ',' << (sample.observed ? 1 : 0) << ',';
            if (sample.observed) {
                output << sample.sequence << ',' << sample.mid_ticks_x2;
            } else {
                output << ',';
            }
            output << '\n';
        }
    }
    return 0;
}

double median(std::vector<double> values) {
    if (values.empty()) {
        throw std::invalid_argument("cannot take the median of an empty sample");
    }
    std::sort(values.begin(), values.end());
    const std::size_t middle = values.size() / 2;
    if (values.size() % 2 == 1) {
        return values[middle];
    }
    return (values[middle - 1] + values[middle]) / 2.0;
}

int benchmark_command(const int argc, char** argv) {
    if (argc != 6) {
        throw std::invalid_argument(
            "benchmark usage: replay_cli benchmark QUOTE_COUNT EVENT_COUNT REPETITIONS HORIZONS");
    }
    const std::size_t quote_count = std::stoull(argv[2]);
    const std::size_t event_count = std::stoull(argv[3]);
    const std::size_t repetitions = std::stoull(argv[4]);
    const auto horizons = parse_horizons(argv[5]);
    if (quote_count < 100 || event_count == 0 || repetitions == 0 || horizons.empty()) {
        throw std::invalid_argument(
            "benchmark requires at least 100 quotes, one event, one repetition, and one horizon");
    }
    constexpr std::int64_t interval_ns = 100'000;
    if (quote_count - 1 >
        static_cast<std::size_t>(std::numeric_limits<std::int64_t>::max() / interval_ns)) {
        throw std::invalid_argument("quote count overflows the nanosecond benchmark clock");
    }
    std::vector<id::Quote> quotes;
    quotes.reserve(quote_count);
    for (std::size_t index = 0; index < quote_count; ++index) {
        quotes.push_back(id::Quote{
            .exchange_timestamp_ns = static_cast<std::int64_t>(index) * interval_ns,
            .sequence = index,
            .bid_ticks = static_cast<std::int32_t>(10'000 + index % 31),
            .ask_ticks = static_cast<std::int32_t>(10'001 + index % 31),
            .bid_size = 100,
            .ask_size = 100,
        });
    }
    const std::int64_t total_duration_ns =
        static_cast<std::int64_t>(quote_count - 1) * interval_ns;
    const std::int64_t earliest_ns = std::min<std::int64_t>(1'000'000'000, total_duration_ns / 10);
    const std::int64_t latest_ns =
        total_duration_ns - std::min<std::int64_t>(6'000'000'000, total_duration_ns / 10);
    if (latest_ns <= earliest_ns) {
        throw std::invalid_argument("quote duration is too short for benchmark event windows");
    }
    std::vector<id::Event> events;
    events.reserve(event_count);
    const double step_us = static_cast<double>((latest_ns - earliest_ns) / 1000) /
                           static_cast<double>(std::max<std::size_t>(event_count - 1, 1));
    const std::int64_t earliest_us = earliest_ns / 1000;
    for (std::size_t index = 0; index < event_count; ++index) {
        const auto released_at_us = static_cast<std::int64_t>(
            std::nearbyint(static_cast<double>(earliest_us) + static_cast<double>(index) * step_us));
        events.push_back(id::Event{
            .event_id = "event-" + std::to_string(index),
            .released_at_ns = released_at_us * 1000,
        });
    }

    std::vector<double> index_ms;
    std::vector<double> alignment_ms;
    std::uint64_t checksum = 0;
    for (std::size_t repetition = 0; repetition < repetitions; ++repetition) {
        const auto index_started = std::chrono::steady_clock::now();
        const id::QuoteSeries series(quotes);
        const auto index_finished = std::chrono::steady_clock::now();
        const auto alignment_started = std::chrono::steady_clock::now();
        for (const id::Event& event : events) {
            const auto path = series.align(event, horizons, 1000, 2, 1);
            for (const id::Sample& sample : path.samples) {
                checksum += sample.observed ? sample.sequence : 0;
            }
        }
        const auto alignment_finished = std::chrono::steady_clock::now();
        index_ms.push_back(
            std::chrono::duration<double, std::milli>(index_finished - index_started).count());
        alignment_ms.push_back(
            std::chrono::duration<double, std::milli>(alignment_finished - alignment_started)
                .count());
    }
    const double median_alignment_ms = median(alignment_ms);
    const double samples = static_cast<double>(event_count * horizons.size());
    std::cout << std::setprecision(15) << "{\"checksum\":" << checksum
              << ",\"measurements\":{\"alignment_median_ms\":" << median_alignment_ms
              << ",\"index_build_median_ms\":" << median(index_ms)
              << ",\"samples_per_second\":" << samples / (median_alignment_ms / 1000.0)
              << "},\"repetitions\":" << repetitions << ",\"workload\":{\"event_count\":"
              << event_count << ",\"quote_count\":" << quote_count
              << ",\"quote_interval_us\":" << interval_ns / 1000 << ",\"horizons_ms\":[";
    for (std::size_t index = 0; index < horizons.size(); ++index) {
        std::cout << (index == 0 ? "" : ",") << horizons[index];
    }
    std::cout << "],\"samples_per_repetition\":" << event_count * horizons.size() << "}}\n";
    return 0;
}

}  // namespace

int main(const int argc, char** argv) {
    try {
        if (argc < 2) {
            throw std::invalid_argument("expected align or benchmark command");
        }
        const std::string_view command(argv[1]);
        if (command == "align") {
            return align_command(argc, argv);
        }
        if (command == "benchmark") {
            return benchmark_command(argc, argv);
        }
        throw std::invalid_argument("unknown command");
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 2;
    }
}
