#ifdef INCLUDE_VECTOR_HEADER
#include <vector>
#endif

import samples.probe;

int read_via_alias(int value) {
    Samples<int> samples;
    samples.push_back(value);
    return samples.front();
}
