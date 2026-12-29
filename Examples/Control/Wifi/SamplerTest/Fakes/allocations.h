#pragma once
// Observe only the driver context, independently of the I²C handles.
#include <stdlib.h>
void* sensor_alloc(size_t size);
void sensor_free(void* context);
#define malloc sensor_alloc
#define free sensor_free
