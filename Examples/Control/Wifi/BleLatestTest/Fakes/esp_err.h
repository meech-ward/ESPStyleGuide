#pragma once

#include "../../SamplerTest/Fakes/esp_err.h"

#include <cassert>

#define ESP_ERROR_CHECK(call) assert((call) == ESP_OK)
