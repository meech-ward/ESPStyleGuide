module;
#include <vector>

export module samples.control;

export int first_sample(int value) {
    std::vector<int> samples;
    samples.push_back(value);
    return samples.front();
}
