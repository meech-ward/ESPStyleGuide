#pragma once

// Match the S3 integer width and format. These checks make no timing claim.
inline long long esp_timer_get_time() { return 0; }
