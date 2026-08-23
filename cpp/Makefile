CXX ?= clang++
COMMON_FLAGS = -std=c++20 -Wall -Wextra -Wpedantic -Iinclude
RELEASE_FLAGS = -O3 -DNDEBUG
TEST_FLAGS = -O2

.PHONY: all check benchmark clean

all: build/replay_cli

build/replay_cli: src/main.cpp src/replay.cpp include/information_diffusion/replay.hpp
	mkdir -p build
	$(CXX) $(COMMON_FLAGS) $(RELEASE_FLAGS) src/main.cpp src/replay.cpp -o $@

build/test_replay: tests/test_replay.cpp src/replay.cpp include/information_diffusion/replay.hpp
	mkdir -p build
	$(CXX) $(COMMON_FLAGS) $(TEST_FLAGS) tests/test_replay.cpp src/replay.cpp -o $@

check: build/test_replay build/replay_cli
	./build/test_replay

benchmark: build/replay_cli
	./build/replay_cli benchmark 200000 1000 21 0,100,250,500,1000,5000

clean:
	rm -f build/replay_cli build/test_replay
